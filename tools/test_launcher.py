"""Exercise the rendered V2 launcher on macOS with only a temporary home and fake CLI."""

import ctypes
import io
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

RENDER = Path(__file__).resolve().parents[1] / "launcher/render.py"


class LauncherTests(unittest.TestCase):
    """Keep profile checks, terminal handling and CLI arguments observable offline."""

    def setUp(self):
        """Render into a preview, then move both files into a synthetic installation."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / "user"
        self.preview = self.root / "preview"
        self.profile = self.home / ".codex/memory-v2.config.toml"
        self.launcher = self.home / ".local/bin/codex-memory-v2"
        self.work = self.home / ".local/share/codex-memory-v2"
        self.notes = self.home / ".codex/memories_v2/extensions/ad_hoc/notes"
        self.calls = self.home / "calls"
        result = self._render("--output-dir", self.preview)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.home.exists())
        for path in (self.launcher, self.profile):
            path.parent.mkdir(parents=True)
            (self.preview / path.name).rename(path)
        self.notes.mkdir(parents=True)
        self.work.mkdir(parents=True)
        (self.home / ".codex/memories_v2/memory_summary.md").write_text("fixture\n")
        cli = self.launcher.with_name("codex")
        cli.write_text('#!/bin/sh\nprintf "%s\\n" "$PWD" "$CODEX_HOME" "$@" >> "$HOME/calls"\n')
        cli.chmod(0o700)

    def _render(self, *args, home=None, cwd=None):
        return subprocess.run(
            [sys.executable, "-B", RENDER, "--home", home or self.home, *args],
            capture_output=True, check=False, text=True, timeout=10, cwd=cwd,
        )

    def _launch(self, *args, terminal=True, **environment):
        # A pseudo-terminal satisfies the two TTY checks without sending a request.
        master, slave = os.openpty()
        try:
            stream = slave if terminal else subprocess.DEVNULL
            return subprocess.run(
                [self.launcher, *args], check=False, stdin=stream, stdout=stream, stderr=subprocess.PIPE,
                env={"HOME": str(self.home), "PATH": "/usr/bin:/bin", **environment},
                cwd=self.root, text=True, timeout=10,
            )
        finally:
            os.close(slave)
            os.close(master)

    def _reject(self, message, *args, **options):
        result = self._launch(*args, **options)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(message, result.stderr)
        self.assertFalse(self.calls.exists())

    def test_profile_limits_extra_writes_and_disables_generation(self):
        """Check the complete profile policy against the synthetic notes path."""
        settings = [
            line for line in self.profile.read_text().splitlines()
            if line and not line.startswith("#")
        ]
        self.assertEqual(settings, [
            'sandbox_mode = "workspace-write"',
            '[sandbox_workspace_write]',
            f'writable_roots = ["{self.notes}"]',
            'network_access = false',
            '[features]',
            'memories = true',
            '[memories]',
            'version = "v2"',
            'use_memories = true',
            'generate_memories = false',
        ])

    def test_interactive_session_submits_no_request(self):
        """Verify exactly one CLI call without a prompt from the dedicated workspace."""
        result = self._launch()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls.read_text().splitlines(), [
            str(self.work), str(self.profile.parent), "--no-daemon", "--profile", "memory-v2",
        ])
        self.assertEqual(list(self.notes.iterdir()), [])

    def test_requires_terminal_no_arguments_and_exact_homes(self):
        """Refuse unattended use, injected prompts and mismatched homes."""
        self._reject("without arguments", "request")
        self._reject("interactive terminal", terminal=False)
        self._reject("Unexpected Codex home", CODEX_HOME=str(self.root))
        self._reject("Unexpected Codex home", HOME=str(self.root), CODEX_HOME=str(self.profile.parent))

    def test_profile_drift_and_symlink_fail_closed(self):
        """Reject changed bytes and a link to a matching profile."""
        original = self.profile.read_bytes()
        self.profile.write_bytes(original + b"\n")
        self._reject("V2 profile changed")
        self.assertNotEqual(self._render("--check").returncode, 0)
        self.assertEqual(self.profile.read_bytes(), original + b"\n")
        self.profile.write_bytes(original)
        backup = self.profile.rename(self.root / "copy")
        self.profile.symlink_to(backup)
        self._reject("Missing CLI or V2 profile")
        self.assertNotEqual(self._render("--check").returncode, 0)

    def test_rejects_workspace_controls_and_redirected_notes(self):
        """Block a dangling project marker and a notes directory redirected by a link."""
        (self.work / ".git").symlink_to(self.root / "missing")
        self._reject("Unexpected staging workspace entry")
        redirected = self.notes.rename(self.root / "redirected")
        self.notes.symlink_to(redirected)
        self._reject("Missing or redirected V2 notes")

    def test_refuses_parent_project_and_instructions(self):
        """The dedicated workspace must not inherit project controls from a parent."""
        for folder, marker in ((self.work.parent, ".git"), (self.home, "AGENTS.md"),
                               (self.work.parent, ".hg"), (self.work.parent, ".sl"),
                               (self.root, "AGENTS.override.md")):
            with self.subTest(marker=marker):
                path = folder / marker
                path.write_text("fixture")
                self._reject("Unexpected project ancestor")
                path.unlink()

    def test_project_config_in_ancestor(self):
        """Reject ancestor configuration and dangling links but allow the user profile."""
        parent = self.work.parent
        config = parent / ".codex"
        config.mkdir()
        (config / "config.toml").write_text("[sandbox_workspace_write]\nnetwork_access = true\n")
        self._reject("Unexpected project ancestor")
        (config / "config.toml").unlink()
        config.rmdir()
        config.symlink_to(self.root / "missing")
        self._reject("Unexpected project ancestor")
        config.unlink()
        (self.home / ".codex/config.toml").touch()
        self.assertEqual(self._launch().returncode, 0)

    def test_original_check_is_explicit_and_never_renders_an_unguarded_file(self):
        self.assertNotEqual(self._render("--check-original").returncode, 0)
        script = self.launcher.read_bytes()
        original = script.split(b"# Begin ancestor check\n")[0] + script.split(b"# End ancestor check\n")[1]
        self.launcher.write_bytes(original)
        self.assertNotEqual(self._render("--check").returncode, 0)
        self.assertEqual(self._render("--check-original").returncode, 0)
        self.assertEqual(self.launcher.read_bytes(), original)
        self.assertNotEqual(self._render("--check-original", "--output-dir", self.root / "extra").returncode, 0)
        self.assertFalse((self.root / "extra").exists())

    def test_check_compares_bytes_and_modes_without_repair(self):
        """Report installation drift without rewriting files or starting a session."""
        result = self._render("--check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.launcher.chmod(0o755)
        self.assertNotEqual(self._render("--check").returncode, 0)
        self.assertEqual(self.launcher.stat().st_mode & 0o777, 0o755)
        self.launcher.chmod(0o700)
        self.launcher.write_bytes(b"drift")
        self.assertNotEqual(self._render("--check").returncode, 0)
        self.assertEqual(self.launcher.read_bytes(), b"drift")
        self.assertFalse(self.calls.exists())

    def test_check_rejects_matching_profile_swapped_during_verification(self):
        """Swap after the profile or launcher stat without relying on timing."""
        original = Path.lstat
        backup = self.root / "original"
        for trigger in (self.profile, self.launcher):
            with self.subTest(trigger=trigger.name):
                def swap(path, trigger=trigger):
                    info = original(path)
                    if path == trigger and not backup.exists():
                        self.profile.rename(backup)
                        self.profile.symlink_to(backup)
                    return info

                args = [str(RENDER), "--home", str(self.home), "--check"]
                cli = patch.multiple(sys, argv=args, stderr=io.StringIO(), stdout=io.StringIO())
                with patch.object(Path, "lstat", swap), cli:
                    with self.assertRaises(SystemExit) as caught:
                        runpy.run_path(str(RENDER), run_name="__main__")
                self.assertEqual(caught.exception.code, 2)
                self.assertTrue(self.profile.is_symlink())
            if backup.exists():
                backup.replace(self.profile)
        self.assertFalse(self.calls.exists())

    def test_check_rejects_fifo_without_waiting_for_a_writer(self):
        """A nonregular profile must fail without blocking."""
        self.profile.unlink()
        os.mkfifo(self.profile, mode=0o600)
        self.assertEqual(self._render("--check").returncode, 2)

    def test_renderer_rejects_overwrite_and_unsafe_homes(self):
        """Refuse existing outputs and paths unsafe for unquoted substitution."""
        self.assertNotEqual(self._render("--output-dir", self.preview).returncode, 0)
        self.assertEqual(list(self.preview.iterdir()), [])
        unsafe = [self.root / name for name in ("../home", "$USER", 'a"b', "a b")]
        for home in ["relative", *unsafe]:
            with self.subTest(home=home):
                target = self.root / "unsafe"
                self.assertNotEqual(self._render("--output-dir", target, home=home).returncode, 0)
                self.assertFalse(target.exists())

    def test_preview_rejects_linked_parent_and_ancestor_before_creation(self):
        """No preview may appear through a link anywhere in the parent path."""
        target = self.root / "target"
        (target / "child").mkdir(parents=True)
        alias = self.root / "alias"
        alias.symlink_to(target)
        for parent in (alias, alias / "child"):
            with self.subTest(parent=parent):
                output = parent / "preview"
                result = self._render("--output-dir", output)
                self.assertFalse(output.exists())
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")

    def test_preview_supports_relative_output(self):
        """Render under the current working directory without a parent prefix."""
        result = self._render("--output-dir", "relative", cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        for source in (self.launcher, self.profile):
            self.assertEqual((self.root / "relative" / source.name).read_bytes(), source.read_bytes())

    def test_preview_rechecks_parent_even_if_link_points_to_same_directory(self):
        """A renamed parent reached through a new alias must not pass verification."""
        parent = self.root / "parent"
        parent.mkdir()
        moved = self.root / "moved"
        original = os.fdopen

        def move(fd, *args, **kwargs):
            if not moved.exists():
                parent.rename(moved)
                parent.symlink_to(moved)
            return original(fd, *args, **kwargs)

        args = [str(RENDER), "--home", str(self.home), "--output-dir", str(parent / "new")]
        with patch.object(os, "fdopen", move), patch.object(sys, "argv", args), \
                patch.object(sys, "stderr", io.StringIO()), patch.object(sys, "stdout", io.StringIO()) as out, \
                self.assertRaises(SystemExit) as caught:
            runpy.run_path(str(RENDER), run_name="__main__")
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(out.getvalue(), "")
        self.assertTrue(parent.is_symlink())
        self.assertFalse((moved / "new").exists())

    def test_preview_preserves_directory_arriving_during_creation(self):
        """A new directory occupying the destination must receive no preview files."""
        output = self.root / "new"
        original = os.mkdir
        arrival = []

        def occupy(name, *args, **kwargs):
            original(name, *args, **kwargs)
            if not arrival:
                if output.exists():
                    output.rename(self.root / "displaced")
                original(output, 0o700)
                arrival.append(output.stat())

        args = [str(RENDER), "--home", str(self.home), "--output-dir", str(output)]
        cli = patch.multiple(sys, argv=args, stderr=io.StringIO(), stdout=io.StringIO())
        with patch.object(os, "mkdir", occupy), cli:
            with self.assertRaises(SystemExit) as caught:
                runpy.run_path(str(RENDER), run_name="__main__")
        self.assertEqual(caught.exception.code, 2)
        self.assertTrue(os.path.samestat(arrival[0], output.stat()))
        self.assertEqual(list(output.iterdir()), [])

    def test_exclusive_rename_preserves_empty_arrival(self):
        """Create a competing directory after the last check, at the native rename."""
        renderer = runpy.run_path(str(RENDER))
        rename = ctypes.CDLL(None, use_errno=True).renameatx_np
        rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                           ctypes.c_char_p, ctypes.c_uint)
        rename.restype = ctypes.c_int
        output = self.root / "collision"
        arrivals = []

        def collide(*args):
            """Leave an empty directory that a normal rename could replace."""
            output.mkdir(mode=0o700)
            arrivals.append(output.stat())
            return rename(*args)

        with patch.object(ctypes, "CDLL") as library:
            library.return_value.renameatx_np = collide
            with self.assertRaises(FileExistsError):
                renderer["_preview"](output, renderer["render"](str(self.home)))
        self.assertEqual(len(arrivals), 1)
        self.assertTrue(os.path.samestat(arrivals[0], output.stat()))
        self.assertEqual(list(output.iterdir()), [])
        stage, = self.root.glob(".preview-*")
        self.assertEqual(len(list(stage.iterdir())), 2)

    def test_preview_rejects_staging_replacement_at_open(self):
        """A replacement for the observed staging directory must receive no files."""
        output = self.root / "new"
        moved = self.root / "moved"
        original = os.open

        def replace(name, flags, *args, **kwargs):
            if flags & os.O_DIRECTORY and str(name).startswith(".preview-"):
                staged = self.root / name
                staged.rename(moved)
                staged.mkdir(mode=0o700)
            return original(name, flags, *args, **kwargs)

        args = [str(RENDER), "--home", str(self.home), "--output-dir", str(output)]
        cli = patch.multiple(sys, argv=args, stderr=io.StringIO(), stdout=io.StringIO())
        with patch.object(os, "open", replace), cli:
            with self.assertRaises(SystemExit) as caught:
                runpy.run_path(str(RENDER), run_name="__main__")
        self.assertEqual(caught.exception.code, 2)
        self.assertFalse(output.exists())
        self.assertEqual(list(moved.iterdir()), [])
        replacement, = self.root.glob(".preview-*")
        self.assertEqual(list(replacement.iterdir()), [])

    def test_preview_stays_private_under_permissive_umask(self):
        """Start with private files and flush the launcher before enabling execution."""
        output = self.root / "new"
        args = [str(RENDER), "--home", str(self.home), "--output-dir", str(output)]
        opened = []
        original = os.fdopen
        chmod = os.fchmod

        def inspect(fd, *args, **kwargs):
            opened.append(os.fstat(fd).st_mode & 0o777)
            return original(fd, *args, **kwargs)

        def inspect_executable(fd, mode):
            if mode & 0o111:
                self.assertFalse(output.exists())
                staged, = self.root.glob("*/" + self.launcher.name)
                self.assertTrue(os.path.samestat(staged.stat(), os.fstat(fd)))
                self.assertEqual(staged.read_bytes(), self.launcher.read_bytes())
            chmod(fd, mode)

        old = os.umask(0)
        try:
            with patch.object(os, "fdopen", inspect), patch.object(os, "fchmod", inspect_executable), \
                    patch.object(sys, "argv", args), \
                    patch.object(sys, "stdout", io.StringIO()):
                runpy.run_path(str(RENDER), run_name="__main__")
        finally:
            os.umask(old)
        self.assertEqual(opened, [0o600, 0o600])
        self.assertEqual((output / self.launcher.name).stat().st_mode & 0o777, 0o700)

    def test_preview_detects_moved_directory(self):
        """A replaced output path cannot turn a displaced preview into success."""
        output = self.root / "new"
        moved = self.root / "moved"
        original = os.stat

        def move(path, *args, **kwargs):
            info = original(path, *args, **kwargs)
            if path == output.name:
                output.rename(moved)
                output.mkdir()
                return original(path, *args, **kwargs)
            return info

        args = [str(RENDER), "--home", str(self.home), "--output-dir", str(output)]
        with patch.object(os, "stat", move), patch.object(sys, "argv", args), \
                patch.object(sys, "stderr", io.StringIO()) as err, self.assertRaises(SystemExit):
            runpy.run_path(str(RENDER), run_name="__main__")
        self.assertIn("Preview directory changed", err.getvalue())
        self.assertEqual(list(output.iterdir()), [])
        self.assertEqual((moved / self.launcher.name).read_bytes(), self.launcher.read_bytes())


if __name__ == "__main__":
    unittest.main()
