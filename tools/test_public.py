"""Exercise the public checker against a separate Git index."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CHECK = Path(__file__).with_name("check_public.py")


class PublicFiles(unittest.TestCase):
    """Distinguish staged content from unstaged repairs in a tiny repository."""

    def setUp(self):
        """Create an index with an allowlist, a guide and a Python file."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = {"HOME": tmp.name, "PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1"}
        self.root = Path(tmp.name) / "repo"
        self.root.mkdir()
        (self.root / "tools").mkdir()
        self.script = self.root / "tools/check_public.py"
        self.script.write_bytes(CHECK.read_bytes())
        self.rules = self.root / ".gitignore"
        self.rules.write_text("!/.gitignore\n!/README.md\n!/sample.py\n!/tools/check_public.py\n")
        self.sample = self.root / "sample.py"
        self.sample.write_text("pass\n")
        self.guide = self.root / "README.md"
        self.guide.write_text("[sample](sample.py)\n")
        self._git("init", "-q")
        self._git("add", "-f", ".")
        self._check(0)

    def _git(self, *args):
        """Run Git without inherited repository, index or user settings."""
        return subprocess.check_output(["git", *args], cwd=self.root, env=self.env, text=True).strip()

    def _check(self, code, message=""):
        result = subprocess.run([sys.executable, "-IB", self.script], cwd=self.root, env=self.env,
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertIn(message, result.stderr)

    def test_unstaged_errors_are_ignored(self):
        """A valid index remains valid while local edits are incomplete."""
        self.sample.write_text("bad !")
        self.guide.write_text("[missing](missing)")
        self._check(0)

    def test_intent_to_add_is_not_staged(self):
        """The next commit must contain every file on the public list."""
        self.rules.write_text(self.rules.read_text() + "!/extra.py\n")
        self._git("add", ".gitignore")
        (self.root / "extra.py").touch()
        self._git("add", "-N", "extra.py")
        self._check(1, "public allowlist")

    def test_replacement_cannot_mask_invalid_source(self):
        """Check committed blob bytes even with a local replacement ref."""
        good = self._git("rev-parse", ":sample.py")
        self.sample.write_text("bad !")
        self._git("add", "sample.py")
        self._git("replace", self._git("rev-parse", ":sample.py"), good)
        self._check(1, "SyntaxError")

    def test_unstaged_permission_does_not_allow_extra_file(self):
        """Ignore an allowlist addition outside the index."""
        (self.root / "extra").touch()
        self._git("add", "-f", "extra")
        self.rules.write_text(self.rules.read_text() + "!/extra\n")
        self._check(1, "public allowlist")

    def test_unstaged_fixes_do_not_hide_errors(self):
        """Check the staged Python and Markdown even after local repairs."""
        for path, bad in [(self.sample, "bad !"), (self.guide, "[broken](missing)")]:
            with self.subTest(path=path.name):
                good = path.read_bytes()
                path.write_text(bad)
                self._git("add", path.name)
                path.write_bytes(good)
                self._check(1, "SyntaxError" if path == self.sample else "tracked file")
                self._git("add", path.name)

    def test_staged_link_is_rejected(self):
        """A regular working file cannot conceal a symlink in Git."""
        self.sample.unlink()
        self.sample.symlink_to("README.md")
        self._git("add", "sample.py")
        self.sample.unlink()
        self.sample.write_text("pass\n")
        self._check(1, "regular files")
