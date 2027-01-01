"""Check the public file list, Python syntax and local Markdown links."""

from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def main():
    """Fail if the tracked files differ from the explicit list or a link breaks."""
    files = set(subprocess.check_output(
        ["git", "ls-files", "-z"], cwd=ROOT, text=True
    ).split("\0")[:-1])
    allowed = {
        line[2:] for line in (ROOT / ".gitignore").read_text().splitlines()
        if line.startswith("!/") and not line.endswith("/")
    }
    if files != allowed:
        raise SystemExit("Tracked files differ from the public allowlist. Review git ls-files.")
    for name in sorted(files):
        path = ROOT / name
        if path.is_symlink() or not path.is_file():
            raise SystemExit("Expected only regular files in the public checkout")
        if path.suffix == ".py":
            compile(path.read_bytes(), name, "exec")
        if path.suffix == ".md":
            for link in re.findall(r"\]\(([^)]+)\)", path.read_text()):
                target = link.split("#")[0]
                if not target or target.startswith(("https://", "http://")):
                    continue
                relative = (path.parent / target).resolve().relative_to(ROOT)
                if str(relative) not in files:
                    raise SystemExit(f"Broken local link in {name}: {target}")
    print(f"Checked {len(files)} public files")


if __name__ == "__main__":
    main()
