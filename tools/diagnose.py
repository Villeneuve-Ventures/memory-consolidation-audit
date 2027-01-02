"""Check cost snapshot retries and CLI retention with a trusted skill's fixtures."""

import argparse
import importlib.util
import itertools
import sqlite3
import sys
import tempfile
import unittest
from contextlib import ExitStack, closing
from pathlib import Path
from unittest.mock import patch


class Diagnostics(unittest.TestCase):
    """Exercise the selected skill using only synthetic inputs."""

    def test_three_database_epochs(self):
        """Check stable capture, one complete retry and failure on repeated WAL drift."""
        baseline = self._capture(0)
        self.assertEqual(self._capture(1), baseline)
        self._capture(2)

    def _capture(self, drifts):
        """Commit to all three fixture WALs just before the scheduler WAL copy."""
        import audit_cost as cost
        from test_audit_cost import Costs

        with ExitStack() as stack:
            case = Costs()
            stack.callback(case.doCleanups)
            fixture = case._fixture()
            self.assertEqual(fixture.home.parent, Path(tempfile.gettempdir()).resolve())
            fixture.run_health()
            sources = [fixture.home / name for name in ("a", "b", "sqlite/codex.db")]
            scheduler_wal = sources[2].with_name("codex.db-wal")
            sidecars = {p: (Path(str(p) + "-wal"), Path(str(p) + "-shm")) for p in sources}
            writers = [stack.enter_context(closing(sqlite3.connect(p))) for p in sources]
            for db in writers:
                self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
                db.execute("PRAGMA wal_autocheckpoint=0")
                db.executescript("CREATE TABLE fixture_epoch(n INTEGER); INSERT INTO fixture_epoch VALUES(0);")

            protected = sources + list(itertools.chain(*sidecars.values())) + [fixture.output, fixture.ledger]
            expected = {p: p.read_bytes() for p in protected}
            scratch, epochs = [], []
            copies = {}
            original_copy = cost.ss._copy_database_file
            original_observe = cost.observations

            def copy(source, destination, stamp, budget):
                """Inject changes after the first two database copies in each affected attempt."""
                if source == sources[0]:
                    self.assertFalse(any(p.exists() for p in scratch))
                    scratch.append(destination.parent)
                    copies.clear()
                if source in sources:
                    copies[source] = destination
                if source == scheduler_wal and len(scratch) <= drifts:
                    for path, db in zip(sources, writers):
                        self.assertEqual({p: p.read_bytes() for p in protected}, expected)
                        db.execute("UPDATE fixture_epoch SET n=n+1")
                        db.commit()
                        expected.update({p: p.read_bytes() for p in sidecars[path]})
                return original_copy(source, destination, stamp, budget)

            def observe(home, state, history, scheduler, *args, **kwargs):
                """Read epoch markers through the exact connections used for attribution."""
                for source, db in zip(sources, (state, history, scheduler)):
                    main, = (row[2] for row in db.execute("PRAGMA database_list") if row[1] == "main")
                    path = Path(main).resolve(strict=True)
                    self.assertEqual(path, copies[source].resolve(strict=True), "expected scratch database")
                    self.assertFalse(any(path.samefile(live) for live in sources), "expected scratch database")
                epochs.append([db.execute("SELECT n FROM fixture_epoch").fetchone()[0]
                               for db in (state, history, scheduler)])
                return original_observe(home, state, history, scheduler, *args, **kwargs)

            stack.enter_context(patch.object(cost.ss, "_copy_database_file", copy))
            stack.enter_context(patch.object(cost, "observations", observe))
            usage = ("automation_cron_scheduled", 110, 80, 10)
            read_usage = stack.enter_context(patch.object(cost, "read_usage", return_value=usage))
            result = None
            if drifts == 2:
                with self.assertRaisesRegex(cost.ss.SnapshotError, "^database-snapshot-changed$"):
                    cost.report(fixture.cfg, 1300)
                read_usage.assert_not_called()
                self.assertEqual(epochs, [])
            else:
                result = cost.report(fixture.cfg, 1300)
                read_usage.assert_called_once()
                self.assertEqual(epochs, [[drifts] * 3])
                self.assertEqual(result["last_7d"]["total"], 110)
            self.assertEqual(len(scratch), min(drifts + 1, 2))
            self.assertEqual(len(set(scratch)), len(scratch))
            self.assertFalse(any(p.exists() for p in scratch))
            self.assertEqual({p: p.read_bytes() for p in protected}, expected)
            return result

    def test_cli_wordings(self):
        """Check 12 accepted names and 780 evidence, wording and pairwise controls."""
        from retention import check_retention
        from test_retention import LandmarkTests, V2

        LandmarkTests.setUpClass()
        rule, = (r for r in LandmarkTests.spec["rules"] if r["id"] == "cli-v2")
        spec = {"version": 1, "rules": [rule]}
        path = rule["source"]
        note = LandmarkTests.CLI_NOTE

        def status(text, source=note):
            row, = check_retention(spec, {V2: text, "v2/" + path: source})
            return row["status"]

        names = [" ".join(filter(None, fields)) for fields in itertools.product(
            ("", "the"), ("", "active", "current"), ("", "Codex"), ("CLI",)
        )]
        self.assertEqual(len(set(names)), 12)
        instruction = ("Resolve {} executable, symlink and install route before updating, "
                       "then verify with `codex --version`.")
        reference = f" {path} [ad-hoc note]"
        # The example has no partial-match state. Removing the anchor is
        # always missing, even for a detector that recognizes partial matches.
        incomplete = "missing" if getattr(LandmarkTests, "CLI_EXAMPLE", False) is True else "ambiguous"
        missing_anchor = (("symlink and ", ""), ("install route", "unrelated route"))
        changes = (
            ("before updating", "after updating"),
            ("then verify", "then optionally verify"), ("Resolve", "Do not resolve"),
            ("Resolve", "If needed, resolve"), ("Resolve", "Never resolve"), ("Resolve", "Resolve some other"),
            ("--version", "--help"), ("version`.", "version` only when convenient."),
            (path, Path(path).name), (path, path + ".bak"), ("[ad-hoc note]", ""),
        )
        for name in names:
            cue = "- " + instruction.format(name) + reference
            self.assertEqual(status(cue), "present", name)
            for old, new in missing_anchor:
                self.assertIn(old, cue)
                self.assertEqual(status(cue.replace(old, new)), "missing", (name, old))
            for old, new in changes:
                self.assertIn(old, cue)
                self.assertEqual(status(cue.replace(old, new)), incomplete, (name, old))
            for term in ("authorized update path", "observation is historical", "Recheck the current installation"):
                self.assertIn(term, note)
                self.assertEqual(status(cue, note.replace(term, "")), incomplete, (name, term))
            self.assertEqual(status(cue, None), "unverified", name)
            for other in names:
                repeated = instruction.format(other)
                for extra in (f"\n- Never resolve {other} executable before updating.",
                              f"\n- Don’t resolve {other} executable.",
                              " " + repeated + reference,
                              "\n  Context: " + repeated[:-1] + " only when convenient."):
                    self.assertEqual(status(cue + extra), incomplete, (name, extra))


def main():
    """Run both diagnostics against the explicit target and return a shell status."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, required=True, help="trusted skill scripts directory")
    scripts = parser.parse_args().scripts.resolve()
    for name in ("audit_cost.py", "test_audit_cost.py", "retention.py", "test_retention.py",
                 "source_snapshot.py", "test_health.py", "test_study.py",
                 "../references/retention.json"):
        if not (scripts / name).is_file():
            parser.error(f"--scripts target lacks {name}")
    # -B prevents writes but still allows timestamp-matched stale bytecode reads.
    sys.pycache_prefix = "/dev/null"
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(scripts))
    # The skill is flat. A sibling package can mask a transitive dependency too.
    for expected in scripts.iterdir():
        if expected.suffix != ".py":
            continue
        # find_spec imports dotted names' parents and raises for this script's __main__.
        if "." in expected.stem or expected.stem == "__main__":
            parser.error(f"--scripts cannot load {expected.name} as a flat module")
        spec = importlib.util.find_spec(expected.stem)
        if not spec or spec.origin != str(expected) or expected.is_symlink() or not expected.is_file():
            parser.error(f"--scripts must load {expected.name} directly")
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Diagnostics)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if result.testsRun != 2 or result.skipped:
        print("Both diagnostics must run without skips.", file=sys.stderr)
        return 1
    return int(not result.wasSuccessful())


if __name__ == "__main__":
    sys.exit(main())
