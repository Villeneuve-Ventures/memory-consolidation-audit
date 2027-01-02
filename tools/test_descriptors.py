"""Check descriptor lifetimes using only temporary files on macOS."""

from contextlib import contextmanager
import errno
import os
from pathlib import Path
import runpy
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import release

RENDER = runpy.run_path(str(Path(__file__).resolve().parents[1] / "launcher/render.py"))


class DescriptorTests(unittest.TestCase):
    """Exercise real descriptor cleanup on normal and exceptional exits."""

    def setUp(self):
        """Use a canonical path so the link-free directory walk reaches the fixture."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    @contextmanager
    def assert_descriptors_closed(self):
        """Check that no tracked descriptor still refers to the opened file on return."""
        opened = {}

        def track(*args, **kwargs):
            fd = os.open(*args, **kwargs)
            opened[fd] = os.fstat(fd)
            return fd

        # Keep the process-wide os module intact. run_path returns a copy of
        # the globals, so use the renderer function's actual namespace.
        tracked = SimpleNamespace(**vars(os))
        tracked.open = track
        with patch.dict(RENDER["_check"].__globals__, os=tracked), patch.object(release, "os", tracked):
            yield
        self.assertTrue(opened, "operation did not open any descriptors")
        for fd, original in opened.items():
            try:
                current = os.fstat(fd)
            except OSError as error:
                self.assertEqual(error.errno, errno.EBADF)
            else:
                # A closed descriptor number can be reused. Never close it here.
                self.assertFalse(os.path.samestat(original, current), f"descriptor {fd} still open")

    def test_check_closes_files_on_success_and_mismatch(self):
        """A mismatch in the second file must also release the first file."""
        files = [(Path(name), 0o600, b"ok") for name in ("first", "second")]
        for name, mode, data in files:
            (self.root / name).write_bytes(data)
            (self.root / name).chmod(mode)
        with self.assert_descriptors_closed():
            RENDER["_check"](self.root, files)
        (self.root / "second").write_bytes(b"no")
        with self.assert_descriptors_closed(), self.assertRaisesRegex(ValueError, "Content differs"):
            RENDER["_check"](self.root, files)

    def test_preview_closes_directories_on_success_and_collision(self):
        """Exercise both parent checks and a failed write in a staged directory."""
        target = self.root / "preview"
        files = [(Path("example"), 0o600, b"ok")]
        with self.assert_descriptors_closed():
            RENDER["_preview"](target, files)
        self.assertEqual((target / "example").read_bytes(), b"ok")
        with self.assert_descriptors_closed(), self.assertRaises(FileExistsError):
            RENDER["_preview"](self.root / "collision", files * 2)

    def test_preview_recheck_closes_reopened_parent_on_mismatch(self):
        """A different directory identity must fail without leaking the reopened path."""
        target = self.root / "preview"
        target.mkdir()
        parent = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            with self.assert_descriptors_closed(), self.assertRaisesRegex(ValueError, "Preview directory changed"):
                RENDER["_verify_preview"](parent, target, self.root.stat())
        finally:
            os.close(parent)

    def test_swap_closes_both_directory_walks_on_success_and_failure(self):
        """A failed exchange must release both pinned parents."""
        left = self.root / "left"
        right = self.root / "nested" / "right"
        right.parent.mkdir()
        left.write_bytes(b"a")
        right.write_bytes(b"b")
        with self.assert_descriptors_closed():
            release._swap(left, right)
        self.assertEqual((left.read_bytes(), right.read_bytes()), (b"b", b"a"))
        right.unlink()
        with self.assert_descriptors_closed(), self.assertRaises(FileNotFoundError):
            release._swap(left, right)
        right.parent.rmdir()
        with self.assert_descriptors_closed(), self.assertRaises(FileNotFoundError):
            release._swap(left, right)
