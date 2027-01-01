"""Exercise the release CLI against synthetic repositories, installations and ledgers."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import release

TOOLS = Path(__file__).resolve().parent
SCRIPTS = TOOLS / "fixtures/release"
with patch.object(sys, "path", [str(SCRIPTS), *sys.path]):
    import audit_gate as gate
    import correction_queue as queue


def _stat_with(info, **changes):
    """Override only the specified stat attributes, preserving subsecond timestamps."""
    fields = {name: getattr(info, name) for name in dir(info) if name.startswith("st_")}
    fields.update(changes)
    return SimpleNamespace(**fields)


class ReleaseTests(unittest.TestCase):
    """No fixture can select the real home, repository or installation."""

    def setUp(self):
        """Pin synthetic validator modules and an inert candidate in two local revisions."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / ".codex"
        self.repo = self.root / "Documents/Example" / release.NAME
        self.source = self.repo / "skill"
        self.tool = self.repo / "tools/release.py"
        self.tool.parent.mkdir(parents=True)
        shutil.copyfile(TOOLS / "release.py", self.tool)
        self.env = {"HOME": str(self.root), "PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1"}
        self.git("init", "-q")
        (self.source / "scripts").mkdir(parents=True)
        (self.source / "references").mkdir()
        for module in release.VALIDATORS:
            name = module + ".py"
            shutil.copyfile(SCRIPTS / name, self.source / "scripts" / name)
        self.admin = self.home / "automations/example-daily-audit"
        self.weekly = self.admin.parent / str(uuid4())
        for directory in (self.admin, self.weekly):
            directory.mkdir(parents=True)
            (directory / "automation.toml").write_text("fixture")
        (self.admin / "memory-repairs").mkdir()
        mapping = {self.admin.name: "daily", self.weekly.name: "monday"}
        (self.source / "scripts/study.py").write_text(
            f"_AUDITS = {mapping!r}\nraise RuntimeError('must not execute')\n")
        self.changes = ("SKILL.md", "references/example.md")
        for name in self.changes:
            (self.source / name).write_text("old")
        self.base = self.commit()
        self.skill = self.home / "skills" / release.NAME
        shutil.copytree(self.source, self.skill)
        (self.skill / "SKILL.md").chmod(0o640)
        for name in self.changes:
            (self.source / name).write_text("new")
        self.tip = self.commit()

        for name in ("memories", "memories_v2"):
            root = self.home / name
            (root / "extensions").mkdir(parents=True)
            (root / "rollout_summaries").mkdir()
            (root / "memory_summary.md").write_text("protected")
        ledger = self.admin / "audit-state.json"
        cfg = dict(memory_root=str(self.home / "memories"), skill_root=str(self.skill),
                   state_path=str(ledger))
        (self.skill / release.RUNTIME).write_bytes(gate.canonical(cfg))
        scope = gate.scope_id(cfg)
        ledger.write_bytes(gate.canonical(dict(scope=scope, attempt=None)))
        self.health = dict(scope=gate.identity([scope, str(self.home / "memories_v2")]),
                           audit_run=dict(finished=True), corrections=dict(batches={}))
        self.write_health()

    def git(self, *args):
        """Run fixture Git with the temporary home."""
        return subprocess.check_output(["/usr/bin/git", *args], cwd=self.repo, env=self.env).decode().strip()

    def commit(self):
        """Save the synthetic files and return their exact revision."""
        self.git("add", ".")
        self.git("-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", "commit", "-qm", "test")
        return self.git("rev-parse", "HEAD")

    def write_health(self):
        """Publish the synthetic audit envelope."""
        doc = dict(data=self.health, digest=gate.identity(self.health))
        (self.admin / "memory-health.json").write_bytes(gate.canonical(doc))

    def cli(self, *args, fail=False):
        """Exercise actual exit codes with isolated imports and disabled assertions."""
        result = subprocess.run([sys.executable, "-I", "-B", "-O", str(self.tool), *args],
                                env=self.env, check=False, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, int(fail), result.stderr)
        if fail:
            self.assertFalse(result.stdout)
            return result.stderr
        return json.loads(result.stdout)

    def install_args(self):
        """Bind a fixture installation to its CLI preflight for injected failures."""
        plan = self.cli("preflight", self.base, self.tip)
        return release.argparse.Namespace(command="install", current=self.base, target=self.tip,
                                          peer=[], plan=plan["plan"])

    def snapshot(self):
        """Capture protected data, permissions and timestamps, including lock-file creation."""
        return {p: (p.stat().st_mode, p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                for p in self.root.rglob("*")}

    def test_no_tracked_references(self):
        """Install and roll back with only the private runtime under references."""
        for root in (self.source, self.skill):
            (root / "references/example.md").unlink()
        guide = self.source / "SKILL.md"
        guide.write_text("old")
        base = self.commit()
        guide.write_text("new")
        tip = self.commit()
        runtime = (self.skill / release.RUNTIME).read_bytes()
        for action, current, target in (("install", base, tip), ("rollback", tip, base)):
            plan = self.cli("preflight", current, target)
            result = self.cli(action, current, target, "--plan", plan["plan"])
            self.cli("verify", target)
            self.assertFalse((Path(result["backup"]) / release.RUNTIME).exists())
            self.assertEqual((self.skill / release.RUNTIME).read_bytes(), runtime)

    def test_round_trip_and_preview_preservation(self):
        # Distinct target bytes reveal an accidental cross-file substitution.
        (self.source / self.changes[1]).write_bytes(b"other target")
        self.tip = self.commit()
        before = self.snapshot()
        protected = release._protected(self.home, [self.admin, self.weekly])
        self.assertEqual(self.cli("verify", self.base)["verified"], self.base)
        plan = self.cli("preflight", self.base, self.tip)
        self.assertEqual(self.snapshot(), before)
        self.cli("rollback", self.base, self.tip, "--plan", plan["plan"], fail=True)
        self.assertEqual(self.snapshot(), before)
        done = self.cli("install", self.base, self.tip, "--plan", plan["plan"])
        self.assertEqual(release._protected(self.home, [self.admin, self.weekly]), protected)
        self.assertEqual((self.skill / self.changes[1]).read_bytes(), b"other target")
        backup = Path(done["backup"])
        self.assertEqual(backup.parent, self.repo.parent)
        self.assertEqual(backup.stat().st_mode & 0o777, 0o700)
        self.assertEqual(gate.identity(gate.read_json(backup / "plan.json")), plan["plan"])
        self.assertFalse((backup / release.RUNTIME).exists())
        self.assertEqual((backup / "SKILL.md").read_text(), "old")
        self.assertEqual((self.skill / "SKILL.md").stat().st_mode & 0o777, 0o640)
        self.cli("verify", self.tip)
        (backup / "SKILL.md").write_text("never restore this")
        plan = self.cli("preflight", self.tip, self.base)
        undone = self.cli("rollback", self.tip, self.base, "--plan", plan["plan"])
        self.assertEqual(release._protected(self.home, [self.admin, self.weekly]), protected)
        self.assertNotEqual(undone["backup"], done["backup"])
        self.cli("verify", self.base)
        self.assertEqual(self.snapshot()[self.skill / release.RUNTIME], before[self.skill / release.RUNTIME])

    def test_refuse_drift_links_tree_changes_and_unsafe_args(self):
        self.git("checkout", "-q", "--detach", self.base)
        self.assertEqual(self.cli("verify", self.base)["verified"], self.base)
        self.assertIn("expected full commit ID", self.cli("verify", "HEAD", fail=True))
        self.git("checkout", "-q", "--detach", self.tip)
        escape = self.home / "escape"
        escape.mkdir()
        (escape / "automation.toml").write_text("fixture")
        error = self.cli("preflight", self.base, self.tip, "--peer", "../escape", fail=True)
        self.assertRegex(error, r"^Release stopped: ValueError: .*UUID")
        extra = self.source / "scripts/extra.py"
        extra.write_text("extra")
        self.cli("preflight", self.base, self.tip, fail=True)
        self.cli("preflight", self.base, self.commit(), fail=True)
        extra.unlink()
        extra.symlink_to("../SKILL.md")
        self.cli("preflight", self.base, self.commit(), fail=True)
        installed = self.skill / "SKILL.md"
        installed.write_text("local edit")
        self.cli("verify", self.base, fail=True)
        installed.unlink()
        installed.symlink_to(self.skill / "references/example.md")
        self.cli("verify", self.base, fail=True)

    def test_idle_guards_and_lock_contention(self):
        plan = self.cli("preflight", self.base, self.tip)
        for path in ("memory-repairs/native.json", "memory-health.json", "audit-state.json"):
            with gate.locked(self.admin / path):
                error = self.cli("install", self.base, self.tip, "--plan", plan["plan"], fail=True)
                self.assertIn("gate_busy", error)
        self.health["audit_run"]["finished"] = False
        self.write_health()
        self.cli("preflight", self.base, self.tip, fail=True)
        self.health["audit_run"]["finished"] = True
        self.health["corrections"]["batches"] = {"case": {"verified": None}}
        self.write_health()
        self.cli("preflight", self.base, self.tip, fail=True)
        self.health["corrections"]["batches"] = {}
        self.write_health()
        (self.admin / "memory-repairs/claim").mkdir()
        self.cli("preflight", self.base, self.tip, fail=True)
        self.assertFalse(list(self.repo.parent.glob("memory-audit-backup-*")))
        self.cli("verify", self.base)

    def test_busy_or_foreign_ledger_stops_before_backup(self):
        """Check the CLI rejects active attempts and mismatched runtime scopes."""
        ledger = self.admin / "audit-state.json"
        original = gate.read_json(ledger)
        for change in ({"attempt": "running"}, {"scope": "other"}):
            with self.subTest(change=change):
                ledger.write_bytes(gate.canonical(dict(original, **change)))
                error = self.cli("preflight", self.base, self.tip, fail=True)
                self.assertIn("ledger busy or wrong scope", error)
        self.assertFalse(list(self.repo.parent.glob("memory-audit-backup-*")))

    def test_old_access_time_does_not_invalidate_unchanged_file(self):
        """A read can update atime even when the content and permissions are stable."""
        path = self.skill / "SKILL.md"
        before = path.stat()
        os.utime(path, ns=(1, before.st_mtime_ns))
        after = path.stat()
        self.assertNotEqual(before.st_atime_ns, after.st_atime_ns)
        # Keep ctime fixed and vary only atime, independent of mount policy.
        info = _stat_with(after, st_atime_ns=before.st_atime_ns, st_atime=before.st_atime)
        self.assertEqual(release._stamp(info), release._stamp(after))
        self.cli("verify", self.base)

    def test_stale_protected_files_stop_before_backup(self):
        peer = self.admin.parent / str(uuid4())
        peer.mkdir()
        schedule = peer / "automation.toml"
        schedule.write_text("fixture")
        args = (self.base, self.tip, "--peer", peer.name)
        for path in (schedule, self.weekly / "automation.toml", self.home / "memories_v2/memory_summary.md",
                     self.skill / release.RUNTIME):
            plan = self.cli("preflight", *args)
            path.write_bytes(path.read_bytes() + b" ")
            self.assertIn("stale plan", self.cli("install", *args, "--plan", plan["plan"], fail=True))
        self.assertFalse(list(self.repo.parent.glob("memory-audit-backup-*")))

    def test_interruption_after_replace_and_conflict(self):
        """Restore our files after a late error while preserving any competing edits."""
        plan = self.cli("preflight", self.base, self.tip)
        replace = release._replace
        first = self.skill / self.changes[0]

        def interrupted(*args, **kwargs):
            replace(*args, **kwargs)
            if args[1] == self.skill / self.changes[1] and args[3] == b"new":
                if conflict:
                    first.write_text("external")
                raise OSError("after rename")

        for conflict in (False, True):
            args = release.argparse.Namespace(command="install", current=self.base, target=self.tip,
                                              peer=[], plan=plan["plan"])
            expected = (ValueError, "restore incomplete") if conflict else (OSError, "after rename")
            with patch.object(release, "_installed_gate", return_value=(gate, queue)), \
                    patch.object(release, "_replace", interrupted), self.assertRaisesRegex(*expected):
                release._run(args, self.repo, self.home)
            self.assertEqual(first.read_text(), "external" if conflict else "old")
            self.assertEqual((self.skill / self.changes[1]).read_text(), "old")

    def test_matching_external_file_is_never_rolled_back(self):
        """Another writer may install the same bytes before or after our rename."""
        args = self.install_args()
        replace = release._replace
        first = self.skill / self.changes[0]
        second = self.skill / self.changes[1]

        def publish():
            other = self.root / "competing"
            other.write_bytes(b"new")
            other.chmod(0o640)
            other.replace(first)
            return first.stat().st_ino

        for when in ("before", "after"):
            with self.subTest(when=when):
                first.write_bytes(b"old")
                first.chmod(0o640)
                external = []

                def compete(*params, **kwargs):
                    if params[1] == first and params[3] == b"new" and when == "before":
                        external.append(publish())
                    replace(*params, **kwargs)
                    if params[1] == second and params[3] == b"new" and when == "after":
                        external.append(publish())
                        raise OSError("after competing rename")

                with patch.object(release, "_installed_gate", return_value=(gate, queue)), \
                        patch.object(release, "_replace", compete), self.assertRaises((ValueError, OSError)):
                    release._run(args, self.repo, self.home)
                self.assertEqual(first.read_bytes(), b"new")
                self.assertEqual(external, [first.stat().st_ino])
                self.assertEqual(second.read_bytes(), b"old")

    def test_retired_batches_do_not_hold_a_release(self):
        """Keep active grants and omissions blocking, but allow retired history."""
        batches = self.health["corrections"]["batches"]
        batches["old"] = dict(displaced=True, superseded_by="new")
        batches["new"] = dict(verified={"at": 1000})
        batches["automatic"] = dict(displaced=True, automatic=True)
        self.write_health()
        plan = self.cli("preflight", self.base, self.tip)
        self.assertEqual((plan["current"], plan["target"]), (self.base, self.tip))
        for pending in (dict(displaced=True), dict(omission={"at": 1250})):
            batches["pending"] = pending
            self.write_health()
            self.assertIn("pending correction", self.cli("preflight", self.base, self.tip, fail=True))

    def test_schedule_and_validator_migrations_need_separate_review(self):
        """Reject migrations without executing either candidate module."""
        marker = self.root / "candidate-executed"
        probe = f"from pathlib import Path\nPath({str(marker)!r}).touch()\n"
        for name, migration in (("study.py", "schedule"), ("audit_gate.py", "validator")):
            path = self.source / "scripts" / name
            original = path.read_text()
            try:
                if name == "study.py":
                    path.write_text(probe + original.replace(self.weekly.name, str(uuid4())))
                else:
                    path.write_text(probe)
                error = self.cli("preflight", self.base, self.commit(), fail=True)
                self.assertFalse(marker.exists(), f"executed candidate {name}")
                self.assertIn(f"{migration} migration requires separate review", error)
            finally:
                path.write_text(original)

    def test_same_paths_cannot_hide_git_symlinks(self):
        path = self.source / "SKILL.md"
        path.unlink()
        path.symlink_to("references/example.md")
        self.assertIn("unsupported skill entry", self.cli("preflight", self.base, self.commit(), fail=True))

    def test_racing_edit_during_exchange_survives(self):
        """The atomic swap must preserve even a write after the last old-byte check."""
        target = self.root / "target"
        target.write_bytes(b"old")
        mode = target.stat().st_mode & 0o777
        swap = release._swap

        def race(temp, dest):
            if dest == target and dest.read_bytes() == b"old":
                dest.write_bytes(b"other")
            swap(temp, dest)

        with patch.object(release, "_swap", race), self.assertRaisesRegex(ValueError, "conflict"):
            release._replace(gate, target, b"old", b"new", mode, recovery=self.root)
        self.assertEqual(target.read_bytes(), b"other")

    def test_directory_sync_failure_after_swap_restores_our_file(self):
        """A rename may succeed before the following directory flush fails."""
        args = self.install_args()
        sync = gate._sync_directory
        first = self.skill / self.changes[0]

        def fail_once(folder):
            if folder == self.skill and first.read_bytes() == b"new":
                raise OSError("injected sync failure")
            sync(folder)

        with patch.object(release, "_installed_gate", return_value=(gate, queue)), \
                patch.object(gate, "_sync_directory", fail_once), self.assertRaisesRegex(OSError, "injected"):
            release._run(args, self.repo, self.home)
        self.cli("verify", self.base)

    def test_interrupted_exchange_retains_displaced_file_and_identifies_it(self):
        """A swap can complete before its caller gets control back."""
        target = self.root / "edited"
        target.write_bytes(b"old")
        saved = []
        swap = release._swap

        def interrupted(temp, dest):
            dest.write_bytes(b"other")
            swap(temp, dest)
            saved.append(temp)
            raise KeyboardInterrupt

        with patch.object(release, "_swap", interrupted), patch("sys.stderr") as errors:
            with self.assertRaises(KeyboardInterrupt):
                release._replace(gate, target, b"old", b"new", target.stat().st_mode & 0o777,
                                 recovery=self.root)
        self.assertEqual(saved[0].read_bytes(), b"other")
        self.assertIn(str(saved[0]), str(errors.write.call_args_list))

    def test_late_write_through_original_descriptor_remains_recoverable(self):
        """A previous inode may still be in use after the tool finishes."""
        plan = self.cli("preflight", self.base, self.tip)
        first = self.skill / self.changes[0]
        with first.open("ab") as writer:
            done = self.cli("install", self.base, self.tip, "--plan", plan["plan"])
            writer.write(b" late edit")
        self.assertEqual(first.read_bytes(), b"new")
        self.assertIn(b"old late edit", [p.read_bytes() for p in Path(done["backup"]).rglob("*") if p.is_file()])

    def test_exchange_refusal_preserves_error_and_clean_install(self):
        """A rejected swap must not add an unexpected file under the installed skill."""
        args = self.install_args()
        with patch.object(release, "_installed_gate", return_value=(gate, queue)), \
                patch.object(release, "_swap", side_effect=OSError("swap unavailable")), \
                self.assertRaisesRegex(OSError, "swap unavailable"):
            release._run(args, self.repo, self.home)
        self.cli("verify", self.base)

    def test_competing_publication_during_compensation_takes_precedence(self):
        """A newer external replacement must take priority over the displaced edit."""
        target = self.root / "target"
        target.write_bytes(b"old")
        mode = target.stat().st_mode & 0o777
        swap = release._swap
        original = os.path.samestat
        staged = []

        def race(temp, dest):
            if dest.read_bytes() == b"old":
                dest.write_bytes(b"first")
            swap(temp, dest)
            staged.append(dest.stat())

        def compete(left, right):
            result = original(left, right)
            if staged and result and original(right, staged[0]):
                newer = self.root / "replacement"
                newer.write_bytes(b"second")
                newer.replace(target)
                staged.clear()
            return result

        with patch.object(release, "_swap", race), patch.object(os.path, "samestat", compete), \
                self.assertRaises(ValueError):
            release._replace(gate, target, b"old", b"new", mode, recovery=self.root)
        self.assertEqual(target.read_bytes(), b"second")

    def test_refuses_to_drop_file_specific_acl(self):
        """An unsupported file ACL stops both verification and publication."""
        path = self.skill / self.changes[0]
        subprocess.run(["/bin/chmod", "+a", "everyone deny execute", path], check=True)
        self.assertIn("ACL", self.cli("verify", self.base, fail=True))
        self.assertIn("ACL", self.cli("preflight", self.base, self.tip, fail=True))

    def test_staged_file_replacement_during_sync_stops_before_exchange(self):
        """A substituted staging file must never reach the exchange call."""
        target = self.root / "original"
        target.write_bytes(b"old")
        mode = target.stat().st_mode & 0o777

        def substitute(folder):
            if folder != self.root:
                other = self.root / "other"
                other.write_bytes(b"other")
                other.replace(folder / "exchange")

        with patch.object(gate, "_sync_directory", substitute), patch.object(release, "_swap") as swap, \
                self.assertRaisesRegex(ValueError, "conflicting file identity or ownership"):
            release._replace(gate, target, b"old", b"new", mode, recovery=self.root)
        swap.assert_not_called()
        self.assertEqual(target.read_bytes(), b"old")

    def test_group_drift_on_displaced_inode_is_a_conflict(self):
        """Simulate a group edit at the last possible point before publication."""
        target = self.root / "group"
        target.write_bytes(b"old")
        mode = target.stat().st_mode & 0o777
        swap = release._swap
        prior = target.stat()
        gid = next((g for g in os.getgroups() if g != prior.st_gid), None)
        lstat = Path.lstat

        def displaced_stat(path):
            """On single-group hosts, inject drift only on the displaced original."""
            info = lstat(path)
            if gid is None and path.name == "exchange" and os.path.samestat(info, prior):
                return _stat_with(info, st_gid=prior.st_gid + 1)
            return info

        def change_group(temp, path):
            if gid is not None:
                os.chown(path, -1, gid)
            swap(temp, path)

        with patch.object(Path, "lstat", displaced_stat), patch.object(release, "_swap", change_group), \
                self.assertRaisesRegex(ValueError, "conflicting file identity or ownership"):
            release._replace(gate, target, b"old", b"new", mode, recovery=self.root)
        # The changed group must stay on the displaced inode, never republished.
        self.assertEqual(target.read_bytes(), b"new")
        saved, = self.root.rglob("exchange")
        self.assertTrue(os.path.samestat(saved.stat(), prior))
        self.assertEqual(saved.read_bytes(), b"old")
        if gid is not None:
            self.assertEqual(saved.stat().st_gid, gid)

    def test_compensation_rejects_acl_on_either_file_before_exchange(self):
        """Neither an edited publication nor an unsafe original may be swapped."""
        for name in ("current", "exchange"):
            with self.subTest(name=name):
                folder = self.root / name
                folder.mkdir()
                target, temp = folder / "current", folder / "exchange"
                target.write_bytes(b"new")
                temp.write_bytes(b"old")
                staged, prior = target.stat(), temp.stat()
                changed = folder / name
                subprocess.run(["/bin/chmod", "+a", "everyone deny execute", changed], check=True)
                with patch.object(release, "_swap") as swap, self.assertRaisesRegex(ValueError, "file ACL"):
                    release._compensate(target, temp, staged, b"new", staged.st_mode & 0o777, prior)
                swap.assert_not_called()
                self.assertEqual(temp.read_bytes(), b"old")
                self.assertEqual(target.read_bytes(), b"new")
                acl = subprocess.check_output(["/bin/ls", "-led", changed], text=True)
                self.assertIn("deny execute", acl)

    def test_long_valid_basename_has_a_bounded_recovery_name(self):
        target = self.root / ("x" * 247 + ".py")
        target.write_bytes(b"old")
        release._replace(gate, target, b"old", b"new", target.stat().st_mode & 0o777,
                         recovery=self.root)
        self.assertEqual(target.read_bytes(), b"new")

    def test_interrupt_at_exchange_boundary_restores_owned_file(self):
        """A completed swap can raise before control returns to the publisher."""
        args = self.install_args()
        swap = release._swap
        first = self.skill / self.changes[0]

        def interrupt(left, right):
            swap(left, right)
            if right == first and right.read_bytes() == b"new":
                raise KeyboardInterrupt

        with patch.object(release, "_installed_gate", return_value=(gate, queue)), \
                patch.object(release, "_swap", interrupt), self.assertRaises(KeyboardInterrupt):
            release._run(args, self.repo, self.home)
        self.cli("verify", self.base)

    def test_late_edit_during_second_publication_is_reported(self):
        """Check all displaced files again before declaring the release complete."""
        args = self.install_args()
        swap = release._swap

        def edit(left, right):
            swap(left, right)
            if right == self.skill / self.changes[1] and right.read_bytes() == b"new":
                writer.write(b" edit")

        with (self.skill / self.changes[0]).open("ab", buffering=0) as writer, \
                patch.object(release, "_installed_gate", return_value=(gate, queue)), \
                patch.object(release, "_swap", edit), self.assertRaisesRegex(ValueError, "late edit"):
            release._run(args, self.repo, self.home)
        self.assertEqual((self.skill / self.changes[0]).read_bytes(), b"old edit")
        self.assertEqual((self.skill / self.changes[1]).read_bytes(), b"old")

    def test_directory_alias_is_refused_by_atomic_move(self):
        """Neither the normal exchange nor compensation follows a parent alias."""
        alias = self.root / "alias"
        alias.symlink_to(self.skill, target_is_directory=True)
        staged = self.root / "staged"
        staged.write_bytes(b"new")
        with self.assertRaises(OSError):
            release._swap(staged, alias / self.changes[0])
        self.assertEqual(staged.read_bytes(), b"new")
        self.assertEqual((self.skill / self.changes[0]).read_bytes(), b"old")

    def test_interruption_preserves_simultaneous_edit(self):
        """A late edit must stay live even when the exchange does not return."""
        args = self.install_args()
        swap = release._swap
        first = self.skill / self.changes[0]
        original = first.stat()

        def interrupt(left, right):
            if right == first and right.read_bytes() == b"old":
                right.write_bytes(b"other")
                swap(left, right)
                raise KeyboardInterrupt
            swap(left, right)

        with patch.object(release, "_installed_gate", return_value=(gate, queue)), \
                patch.object(release, "_swap", interrupt), self.assertRaisesRegex(ValueError, "KeyboardInterrupt.*concurrent"):
            release._run(args, self.repo, self.home)
        self.assertTrue(os.path.samestat(original, first.stat()))
        self.assertEqual(first.read_bytes(), b"other")

    def test_recovery_never_unlinks_live_path(self):
        """Interrupt immediately after the first recovery rename, before Python resumes."""
        args = self.install_args()
        first, second = (self.skill / name for name in self.changes)
        prior = first.stat()
        replace, rename = release._replace, release._swap
        recovering = False

        def fail_second(*params, **kwargs):
            nonlocal recovering
            if params[1] == second:
                recovering = True
                raise OSError("second file failed")
            replace(*params, **kwargs)

        def interrupt(left, right):
            rename(left, right)
            if recovering:
                raise KeyboardInterrupt

        with patch.object(release, "_installed_gate", return_value=(gate, queue)), \
                patch.object(release, "_replace", fail_second), patch.object(release, "_swap", interrupt), \
                self.assertRaises(KeyboardInterrupt):
            release._run(args, self.repo, self.home)
        self.assertTrue(first.exists())
        self.assertTrue(os.path.samestat(prior, first.stat()))
        self.cli("verify", self.base)

    def test_recovery_rejects_permission_drift_before_publication(self):
        """A changed mode must never become live, even briefly during recovery."""
        args = self.install_args()
        first, second = (self.skill / name for name in self.changes)
        replace, rename = release._replace, release._swap
        observed = []
        prior = first.stat()

        def fail_second(*params, **kwargs):
            if params[1] == second:
                os.fchmod(writer.fileno(), 0o666)
                raise OSError("second file failed")
            replace(*params, **kwargs)

        def observe(left, right):
            rename(left, right)
            if first.exists():
                observed.append(first.stat().st_mode & 0o777)

        with first.open("rb") as writer, patch.object(release, "_installed_gate", return_value=(gate, queue)), \
                patch.object(release, "_replace", fail_second), patch.object(release, "_swap", observe), \
                self.assertRaisesRegex(ValueError, "restore incomplete.*displaced permissions changed"):
            release._run(args, self.repo, self.home)
        self.assertEqual(set(observed), {0o640})
        self.assertEqual(first.stat().st_mode & 0o777, 0o640)
        self.assertTrue(any(os.path.samestat(p.stat(), prior) for p in self.repo.parent.rglob("exchange")))

    def test_live_publication_drift_before_final_check(self):
        """A matching byte stream cannot prove the first publication is still ours."""
        args = self.install_args()
        first, second = (self.skill / name for name in self.changes)
        swap = release._swap
        gid = next((g for g in os.getgroups() if g != first.stat().st_gid), None)
        changed = []

        def edit(left, right):
            swap(left, right)
            if right == second and not changed:
                if gid is not None:
                    os.chown(first, -1, gid)
                else:
                    other = self.root / "other"
                    shutil.copy2(first, other)
                    other.replace(first)
                changed.append(first.stat())

        with patch.object(release, "_installed_gate", return_value=(gate, queue)), \
                patch.object(release, "_swap", edit), self.assertRaisesRegex(ValueError, "restore incomplete"):
            release._run(args, self.repo, self.home)
        self.assertTrue(os.path.samestat(first.stat(), changed[0]))
        self.assertEqual(first.stat().st_gid, changed[0].st_gid)
        self.assertEqual(first.read_bytes(), b"new")
        self.assertEqual(second.read_bytes(), b"old")

    def test_recheck_destination_after_staging(self):
        """A save by rename during staging must stay at the live path."""
        first = self.skill / self.changes[0]
        other = self.root / "other"
        other.write_bytes(b"edited")
        saved = other.stat()
        sync = gate._sync_directory

        def edit(folder):
            sync(folder)
            if other.exists():
                other.replace(first)

        with patch.object(gate, "_sync_directory", edit), self.assertRaises(ValueError):
            release._replace(gate, first, b"old", b"new", 0o640, recovery=self.root)
        self.assertTrue(os.path.samestat(saved, first.stat()))
        self.assertEqual(first.read_bytes(), b"edited")

    def test_inherited_acl_stops_backup_before_first_write(self):
        """A private mode alone does not exclude inherited directory ACL entries."""
        parent = self.root / "acl-parent"
        parent.mkdir()
        subprocess.run(["/bin/chmod", "+a", "everyone allow read,file_inherit,directory_inherit,only_inherit",
                        parent], check=True)
        with self.assertRaisesRegex(ValueError, "ACL"):
            data = {"SKILL.md": b"old", "scripts/a.py": b"example", "references/b.md": b"sample"}
            release._backup(gate, parent, data, dict.fromkeys(data, 0o640), {})
        folder, = parent.iterdir()
        self.assertEqual(list(folder.iterdir()), [])
