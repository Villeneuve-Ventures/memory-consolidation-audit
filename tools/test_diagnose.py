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
SKILL = COMMAND.parents[1] / "skill"


class DiagnosticCommand(unittest.TestCase):
    """Check target selection and the process status seen by a maintenance caller."""

    def _run(self, *args):
        return subprocess.run(
            [sys.executable, "-I", "-B", "-O", str(COMMAND), *args],
            capture_output=True, check=False, text=True, timeout=30,
        )

    def test_checked_in_fixtures_pass(self):
        result = self._run("--scripts", SKILL / "scripts")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Ran 2 tests", result.stderr)
        self.assertTrue(result.stderr.rstrip().endswith("OK"), result.stderr)

    def test_requires_explicit_scripts_directory(self):
        for args in ((), ("--scripts", SKILL)):
            with self.subTest(args=args):
                result = self._run(*args)
                self.assertEqual(result.returncode, 2)
                self.assertIn("--scripts", result.stderr)

    def test_bad_results_fail_even_with_optimization(self):
        """Report both defects under -O even when cached bytecode masks the lost query."""
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "scripts"
            scripts.mkdir()
            for source in (SKILL / "scripts").glob("*.py"):
                shutil.copyfile(source, scripts / source.name)
            rules = Path(tmp) / "references" / "retention.json"
            rules.parent.mkdir()
            shutil.copyfile(SKILL / "references" / rules.name, rules)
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

    def test_skipped_fixture_cannot_report_success(self):
        """A skipped check must fail the diagnostic even when unittest reports OK."""
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "scripts"
            shutil.copytree(SKILL / "scripts", scripts)
            shutil.copytree(SKILL / "references", scripts.parent / "references",
                            ignore=shutil.ignore_patterns("runtime.json"))
            with (scripts / "test_audit_cost.py").open("a") as out:
                out.write("\nraise unittest.SkipTest('fixture unavailable')\n")
            result = self._run("--scripts", scripts)
            self.assertIn("skipped", result.stderr)
            self.assertEqual(result.returncode, 1, result.stderr)

    def test_invalid_module_names_fail_before_import(self):
        """Reject dotted stems without importing their parent and report __main__ cleanly."""
        for name in ("fixture_parent.backup.py", "__main__.py"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                scripts = Path(tmp) / "scripts"
                shutil.copytree(SKILL / "scripts", scripts)
                shutil.copytree(SKILL / "references", scripts.parent / "references",
                                ignore=shutil.ignore_patterns("runtime.json"))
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
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "scripts"
            shutil.copytree(SKILL / "scripts", scripts)
            shutil.copytree(SKILL / "references", scripts.parent / "references",
                            ignore=shutil.ignore_patterns("runtime.json"))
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
