"""Render the interactive V2 launcher offline or compare it with installed files."""

import argparse
from contextlib import ExitStack
import ctypes
import hashlib
import os
from pathlib import Path
import re
import secrets
import stat

SOURCE = Path(__file__).resolve().parent
PROFILE = Path(".codex/memory-v2.config.toml")
LAUNCHER = Path(".local/bin/codex-memory-v2")


def render(home):
    """Return relative paths, modes and bytes for the specified absolute home.

    Reject unsafe substitutions with ValueError. Template read errors propagate.
    """
    # The installed script uses unquoted literals. Keep substitution inert in both formats.
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+", home) or str(Path(home).resolve()) != home:
        raise ValueError("Use a canonical absolute home with only ASCII letters, digits, /_-.")
    root = home.encode("ascii")
    profile = (SOURCE / (PROFILE.name + ".in")).read_bytes().replace(b"@HOME@", root)
    script = (SOURCE / (LAUNCHER.name + ".in")).read_bytes().replace(b"@HOME@", root)
    digest = hashlib.sha256(profile).hexdigest().encode("ascii")
    return [
        (PROFILE, 0o600, profile),
        (LAUNCHER, 0o700, script.replace(b"@PROFILE_SHA256@", digest)),
    ]


def _stamp(info):
    """Bind file identity, mode and changes without treating reads as edits."""
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def _check(home, files):
    """Read regular files through pinned descriptors and recheck both paths before success."""
    opened = []
    with ExitStack() as stack:
        for relative, mode, content in files:
            path = home / relative
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != mode:
                raise ValueError(f"Expected a regular file with mode {mode:o} at {relative}")
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            stack.callback(os.close, fd)
            expected = _stamp(info)
            if _stamp(os.fstat(fd)) != expected:
                raise ValueError(f"File replaced at {relative}")
            if info.st_size != len(content) or os.read(fd, len(content)) != content:
                raise ValueError(f"Content differs at {relative}")
            opened.append((path, fd, expected))
        for path, fd, expected in opened:
            if _stamp(os.fstat(fd)) != expected or _stamp(path.lstat()) != expected:
                raise ValueError(f"File changed during verification at {path.name}")


def _open_preview_parent(stack, path):
    """Pin each parent component without following links, including for relative paths."""
    fd = None
    for name in path.parts or (".",):
        fd = os.open(name, os.O_SEARCH | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
        stack.callback(os.close, fd)
    return fd


def _verify_preview(parent, path, expected):
    """Reopen the parent without links and verify both directory identities."""
    with ExitStack() as stack:
        current = _open_preview_parent(stack, path.parent)
        entry = os.stat(path.name, dir_fd=current, follow_symlinks=False)
        if (not os.path.samestat(os.fstat(parent), os.fstat(current))
                or not os.path.samestat(expected, entry)):
            raise ValueError("Preview directory changed")


def _publish_preview(parent, staged, name):
    """Rename a complete preview on macOS without replacing a concurrent arrival."""
    rename = ctypes.CDLL(None, use_errno=True).renameatx_np
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    flag = 0x00000004  # RENAME_EXCL
    if rename(parent, os.fsencode(staged), parent, os.fsencode(name), flag):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), name)


def _preview(output, files):
    """Stage private files under a trusted parent and publish only to a new name.

    Leave failed attempts in place for inspection to avoid deleting a changed path.
    """
    if not output.name:
        raise ValueError("Choose a new preview directory name")
    with ExitStack() as stack:
        parent = _open_preview_parent(stack, output.parent)
        try:
            os.stat(output.name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError(f"Preview already exists at {output}")
        staged = ".preview-" + secrets.token_hex(16)
        # The renderer is a single-threaded CLI. Restore the caller's mask.
        mask = os.umask(0o077)
        try:
            os.mkdir(staged, mode=0o700, dir_fd=parent)
        finally:
            os.umask(mask)
        entry = os.stat(staged, dir_fd=parent, follow_symlinks=False)
        directory = os.open(staged, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        stack.callback(os.close, directory)
        info = os.fstat(directory)
        if (not os.path.samestat(entry, info)
                or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700):
            raise ValueError("Expected a private preview directory")
        for relative, mode, content in files:
            fd = os.open(relative.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                         0o600, dir_fd=directory)
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fchmod(stream.fileno(), mode)
        _verify_preview(parent, output.parent / staged, info)
        _publish_preview(parent, staged, output.name)
        _verify_preview(parent, output, info)


def main():
    """Check files without writes or create a private preview through a link-free path."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", required=True, help="absolute home embedded in both files")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true", help="compare installed bytes and modes")
    action.add_argument("--check-original", action="store_true",
                        help="compare only with the original launcher lacking ancestor checks")
    action.add_argument("--output-dir", type=Path, help="create a new directory for offline review")
    args = parser.parse_args()
    try:
        files = render(args.home)
        if args.check_original:
            # Reproduce the pre-guard installation for comparison only. Never emit it.
            relative, mode, script = files[1]
            start = script.index(b"# Begin ancestor check\n")
            stop = script.index(b"# End ancestor check\n") + len(b"# End ancestor check\n")
            _check(Path(args.home), [files[0], (relative, mode, script[:start] + script[stop:])])
            print("Original version matches. It lacks the project ancestor check.")
        elif args.check:
            _check(Path(args.home), files)
            print("V2 profile and launcher match installed bytes and modes.")
        else:
            _preview(args.output_dir, files)
            print("Created an offline preview in", args.output_dir)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
