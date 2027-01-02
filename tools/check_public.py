"""Check staged file names, Python syntax and inline Markdown file links."""

import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def _git(*args):
    """Ignore local replacement refs when checking objects for publication."""
    return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=ROOT)


def _index():
    """Read blob IDs once and reject unresolved entries, links and submodules."""
    # Materialize the same tree as a plain commit, excluding intent-to-add paths.
    tree = _git("write-tree").decode().strip()
    entries = _git("ls-tree", "-rz", tree)
    files = {}
    for entry in entries.split(b"\0")[:-1]:
        header, name = entry.split(b"\t", 1)
        mode, kind, oid = header.split()
        if kind != b"blob" or mode not in (b"100644", b"100755"):
            raise SystemExit("Expected only resolved regular files in the index")
        files[name.decode()] = oid.decode()
    return files


def read_blob(oid):
    """Read the staged version even when a working copy differs."""
    return _git("cat-file", "blob", oid)


def public_files():
    """Return staged paths and blob IDs, exiting on any mismatch with the allowlist."""
    files = _index()
    if ".gitignore" not in files:
        raise SystemExit("Missing public allowlist")
    allowed = {
        line[2:] for line in read_blob(files[".gitignore"]).decode().splitlines()
        if line.startswith("!/") and not line.endswith("/")
    }
    if files.keys() != allowed:
        raise SystemExit("Tracked files differ from the public allowlist. Review git ls-files.")
    return files


def main():
    """Validate the staged sources and guides after checking the public file list."""
    files = public_files()
    for name, oid in files.items():
        if name.endswith(".py"):
            compile(read_blob(oid), name, "exec")
        if name.endswith(".md"):
            for link in re.findall(r"\]\(([^)]+)\)", read_blob(oid).decode()):
                if link.startswith(("https://", "http://")):
                    continue
                relative = os.path.normpath(os.path.join(os.path.dirname(name), link))
                if relative not in files:
                    raise SystemExit(f"Use a link to a tracked file in {name}: {link}")
    print(f"Checked {len(files)} public files")


if __name__ == "__main__":
    main()
