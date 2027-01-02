"""Exercise the diagnostic command in fresh interpreters with no installed data."""

import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

COMMAND = Path(__file__).resolve().with_name("diagnose.py")
FIXTURE = COMMAND.parent / "fixtures" / "diagnose"


class DiagnosticCommand(unittest.TestCase):
    """Check target selection and the process status seen by a maintenance caller."""

    def _run(self, *args):
        return subprocess.run(
            [sys.executable, "-I", "-B", "-O", str(COMMAND), *args],
            capture_output=True, check=False, text=True, timeout=30,
        )

    def _scripts(self):
        """Give each destructive case a separate copy of the synthetic target."""
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        return shutil.copytree(FIXTURE, Path(root.name) / "target") / "scripts"

    def test_checked_in_fixtures_pass(self):
        """Run both diagnostics against the synthetic scripts with no installed skill."""
        result = self._run("--scripts", FIXTURE / "scripts")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Ran 2 tests", result.stderr)
        self.assertTrue(result.stderr.rstrip().endswith("OK"), result.stderr)

    def test_requires_explicit_scripts_directory(self):
        """Reject omitted scripts and a target missing the script entry points."""
        for args in ((), ("--scripts", FIXTURE)):
            with self.subTest(args=args):
                result = self._run(*args)
                self.assertEqual(result.returncode, 2)
                self.assertIn("--scripts", result.stderr)

    def test_wrong_negative_status_fails_under_optimization(self):
        """Reject an unknown result and substitutions between valid negative outcomes."""
        cases = (
            ("all", "unsupported"),
            ("anchor", "ambiguous"),
            ("wording", "unverified"),
            ("evidence", "unverified"),
            ("conflict", "unverified"),
        )
        for case, replacement in cases:
            with self.subTest(case=case):
                scripts = self._scripts()
                with (scripts / "retention.py").open("a") as out:
                    out.write(f"""
_original = check_retention
def check_retention(spec, texts):
    rows = _original(spec, texts)
    cue = texts["v2/memory_summary.md"]
    note = texts.get("v2/" + spec["rules"][0]["source"])
    corrupt = {{
        "all": rows[0]["status"] in ("missing", "ambiguous"),
        "anchor": "unrelated route" in cue,
        "wording": "after updating" in cue,
        "evidence": note is not None and "authorized update path" not in note,
        "conflict": "Never resolve" in cue and "before updating." in cue,
    }}
    if corrupt[{case!r}]:
        rows[0]["status"] = {replacement!r}
    return rows
""")
                result = self._run("--scripts", scripts)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("FAIL: test_cli_wordings", result.stderr)
                self.assertIn(replacement, result.stderr)

    def test_unmarked_target_requires_ambiguous_for_partial_matches(self):
        """A full target distinguishes partial instructions from an absent anchor."""
        scripts = self._scripts()
        with (scripts / "test_retention.py").open("a") as out:
            out.write("\ndel LandmarkTests.CLI_EXAMPLE\n")
        detector = scripts / "retention.py"
        with detector.open("a") as out:
            out.write("""
_example = check_retention
def check_retention(spec, texts):
    rows = _example(spec, texts)
    if rows[0]["status"] == "missing" and "symlink and install route" in texts["v2/memory_summary.md"]:
        rows[0]["status"] = "ambiguous"
    return rows
""")
        result = self._run("--scripts", scripts)
        self.assertEqual(result.returncode, 0, result.stderr)
        with detector.open("a") as out:
            out.write("\ncheck_retention = _example\n")
        result = self._run("--scripts", scripts)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("FAIL: test_cli_wordings", result.stderr)
        self.assertIn("ambiguous", result.stderr)
        self.assertIn("missing", result.stderr)

    def test_bad_results_fail_even_with_optimization(self):
        """Report both defects under -O even when cached bytecode masks the lost query."""
        scripts = self._scripts()
        # Keep a passing -O cache beside a same-size, same-timestamp broken source.
        cost = scripts / "audit_cost.py"
        with cost.open("a") as out:
            out.write("\nif 0:\n    def report(config, now): return {}\n")
        stamp = cost.stat()
        py_compile.compile(str(cost), doraise=True, optimize=1,
                           invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP)
        cost.write_bytes(cost.read_bytes().replace(b"\nif 0:", b"\nif 1:"))
        os.utime(cost, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        # Simulate an accepted conflict in this target only.
        with (scripts / "retention.py").open("a") as out:
            out.write("""
_check = check_retention
def check_retention(spec, texts):
    rows = _check(spec, texts)
    if 'Never resolve the current Codex CLI' in texts['v2/memory_summary.md']:
        rows[0]['status'] = 'present'
    return rows
""")
        result = self._run("--scripts", scripts)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("FAIL: test_three_database", result.stderr)
        self.assertIn("FAIL: test_cli", result.stderr)
        self.assertIn("the current Codex CLI", result.stderr)

    def _reject_snapshot(self, filename, original, replacement):
        """Change one fixture operation and require the database identity check to fail."""
        scripts = self._scripts()
        module = scripts / filename
        source = module.read_text()
        self.assertEqual(source.count(original), 1, filename)
        module.write_text(source.replace(original, replacement))
        result = self._run("--scripts", scripts)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("expected scratch database", result.stderr)

    def test_live_connections_do_not_pass(self):
        """Equal epoch values must not hide a connection to a source database."""
        for name in ("a", "b", "codex.db"):
            with self.subTest(database=name):
                self._reject_snapshot(
                    "source_snapshot.py", "sqlite3.connect(Path(tmp) / db.name)",
                    f"sqlite3.connect(db if db.name == {name!r} else Path(tmp) / db.name)",
                )

    def test_hard_link_at_expected_path_does_not_pass(self):
        """A matching scratch path cannot establish independence from the source inode."""
        self._reject_snapshot(
            "source_snapshot.py", "shutil.copyfile(source, destination)",
            "import os\n    if source.name == 'a':\n        os.link(source, destination)\n"
            "    else:\n        shutil.copyfile(source, destination)",
        )

    def test_swapped_copies_do_not_pass(self):
        """Identical markers cannot establish which copy each connection opened."""
        self._reject_snapshot(
            "audit_cost.py", "observations(config, *databases)",
            "observations(config, *reversed(databases))",
        )

    def test_skipped_fixture_cannot_report_success(self):
        """A skipped check must fail the diagnostic even when unittest reports OK."""
        scripts = self._scripts()
        with (scripts / "test_audit_cost.py").open("a") as out:
            out.write("\nraise unittest.SkipTest('fixture unavailable')\n")
        result = self._run("--scripts", scripts)
        self.assertIn("skipped", result.stderr)
        self.assertEqual(result.returncode, 1, result.stderr)

    def test_invalid_module_names_fail_before_import(self):
        """Reject dotted stems without importing their parent and report __main__ cleanly."""
        for name in ("fixture_parent.backup.py", "__main__.py"):
            with self.subTest(name=name):
                scripts = self._scripts()
                (scripts / name).touch()
                package = scripts / "fixture_parent"
                package.mkdir()
                marker = package / "imported"
                (package / "__init__.py").write_text(
                    "from pathlib import Path\nPath(__file__).with_name('imported').touch()\n"
                )
                result = self._run("--scripts", scripts)
                self.assertFalse(marker.exists(), result.stderr)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("--scripts", result.stderr)
                self.assertIn(name, result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_shadow_package_is_not_the_requested_source(self):
        """A package can silently take precedence over the selected Python file."""
        scripts = self._scripts()
        for name in ("audit_cost", "source_snapshot", "test_study"):
            with self.subTest(module=name):
                source = scripts / (name + ".py")
                package = scripts / name
                package.mkdir()
                source.rename(package / "__init__.py")
                source.write_text("raise RuntimeError('broken')\n")
                result = self._run("--scripts", scripts)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(source.name, result.stderr)
                (package / "__init__.py").replace(source)
                package.rmdir()
