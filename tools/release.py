"""Verify or replace a pinned local skill release. See release.md for the operator contract."""

import argparse
import ast
import hashlib
from contextlib import ExitStack
import ctypes
import errno
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from uuid import UUID

NAME = "memory-consolidation-audit"
RUNTIME = "references/runtime.json"
VALIDATORS = ("source_snapshot", "audit_gate", "ledger_queue", "correction_queue")


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _git(repo, *args, data=None):
    """Read local Git objects without ambient repository overrides or index refreshes."""
    return subprocess.check_output(
        ["/usr/bin/git", "--no-optional-locks", "--no-replace-objects", "-c",
         "core.fsmonitor=false", *args], cwd=repo, input=data,
        env={"PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"},
    )


def _head(repo):
    _require(_git(repo, "rev-parse", "--show-toplevel").decode().strip() == str(repo),
             "unexpected repository root")
    _require(not _git(repo, "status", "--porcelain", "-uall"), "dirty checkout")
    return _git(repo, "rev-parse", "HEAD").decode().strip()


def _blobs(repo, revision, head):
    """Read regular skill blobs at a full commit ID. Never check out the requested tree."""
    _require(re.fullmatch("[0-9a-f]{40}", revision), "expected full commit ID")
    _require(_git(repo, "cat-file", "-t", revision) == b"commit\n", "expected commit")
    _git(repo, "merge-base", "--is-ancestor", revision, head)
    entries = {}
    for record in _git(repo, "ls-tree", "-rz", revision, "skill/").split(b"\0")[:-1]:
        meta, path = record.decode().split("\t", 1)
        mode, kind, oid = meta.split()
        _require(mode == "100644" and kind == "blob" and re.fullmatch(
            r"skill/(SKILL\.md|scripts/[\w-]+\.py|references/[\w-]+\.(md|json))", path, re.ASCII
        ), "unsupported skill entry")
        entries[path[6:]] = oid
    _require("SKILL.md" in entries and RUNTIME not in entries, "invalid skill tree")
    raw = _git(repo, "cat-file", "--batch", data="".join(v + "\n" for v in entries.values()).encode())
    files = {}
    for name, oid in entries.items():
        header, raw = raw.split(b"\n", 1)
        actual, kind, size = header.decode().split()
        length = int(size)
        _require((actual, kind) == (oid, "blob") and raw[length:length + 1] == b"\n", "bad Git blob")
        files[name], raw = raw[:length], raw[length + 1:]
    _require(not raw, "unexpected Git output")
    return files


def _stamp(info):
    """Bind identity, permissions and change times without treating file access as drift."""
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid, info.st_nlink, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def _read(path, *, check_acl=False, expected=None):
    """Read a plain, unaliased file and its permission bits, rejecting link traversal."""
    info = path.lstat()
    if expected is not None:
        _require(os.path.samestat(expected, info)
                 and (info.st_uid, info.st_gid) == (expected.st_uid, expected.st_gid),
                 f"conflicting file identity or ownership {path}")
    _require(path.resolve(strict=True) == path and stat.S_ISREG(info.st_mode)
             and info.st_nlink == 1 and not info.st_mode & 0o7000, f"unsafe file {path}")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        _require(_stamp(info) == _stamp(os.fstat(stream.fileno())), f"file replaced {path}")
        if check_acl:
            _check_acl(stream.fileno())
        data = stream.read()
        after = os.fstat(stream.fileno())
        _require(_stamp(info) == _stamp(after) == _stamp(path.lstat()),
                 f"file changed during read {path}")
    return data, stat.S_IMODE(info.st_mode)


def _files(folder, recursive=True):
    """Enumerate without following links or suppressing directory access errors."""
    _require(folder.resolve(strict=True) == folder, f"unsafe directory {folder}")
    for path in folder.iterdir():
        if stat.S_ISDIR(path.lstat().st_mode):
            if recursive:
                yield from _files(path)
        else:
            yield path


def _check_acl(fd):
    """Refuse extended macOS ACLs instead of replacing them with POSIX modes."""
    libc = ctypes.CDLL(None, use_errno=True)
    get_acl = libc.acl_get_fd_np
    get_acl.argtypes = (ctypes.c_int, ctypes.c_int)
    get_acl.restype = ctypes.c_void_p
    acl = get_acl(fd, 0x100)  # ACL_TYPE_EXTENDED
    if acl:
        libc.acl_free(ctypes.c_void_p(acl))
        raise ValueError("file ACL requires separate review")
    if ctypes.get_errno() != errno.ENOENT:
        raise OSError(ctypes.get_errno(), "cannot verify file ACL")


def _inventory(skill, expected):
    """Verify every installed file except the private config, which is bound separately."""
    installed = {str(p.relative_to(skill)): _read(p, check_acl=True) for p in _files(skill)}
    runtime = installed.pop(RUNTIME)
    _require({k: v[0] for k, v in installed.items()} == expected, "installed skill drift")
    return runtime, {k: v[1] for k, v in installed.items()}


def _installed_gate(before):
    """Import trusted validators from pinned bytes, never from a mutable installation."""
    _require(sys.flags.isolated and sys.dont_write_bytecode, "run with -I -B")
    _require(not set(VALIDATORS).intersection(sys.modules), "validator already loaded")
    with tempfile.TemporaryDirectory() as tmp:
        for name in VALIDATORS:
            Path(tmp, name + ".py").write_bytes(before["scripts/" + name + ".py"])
        sys.path.insert(0, tmp)
        try:
            import audit_gate
            import correction_queue
            for name in VALIDATORS:
                _require(Path(sys.modules[name].__file__) == Path(tmp, name + ".py"),
                         f"unexpected validator source {name}")
            return audit_gate, correction_queue
        finally:
            sys.path.remove(tmp)


def _admins(home, source, peers):
    """Read the established schedule IDs as data. Extra peers are single UUIDs only."""
    tree = ast.parse(source["scripts/study.py"])
    mapping, = [ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "_AUDITS" for t in node.targets)]
    weekly, = [name for name, role in mapping.items() if role == "monday"]
    _require(mapping.get("example-daily-audit") == "daily" and len(mapping) == 2,
             "unknown audit schedule map")
    names = ["example-daily-audit", weekly, *peers]
    _require(len(set(names)) == len(names) and all(str(UUID(n)) == n for n in names[1:]),
             "invalid peer UUID")
    return [home / "automations" / name for name in names]


def _protected(home, admins):
    """Bind both memory corpora and the direct non-lock files of each audit automation."""
    paths = set()
    for root in (home / "memories", home / "memories_v2"):
        paths.update(p for p in _files(root, False)
                     if p.name in ("MEMORY.md", "memory_summary.md", "raw_memories.md"))
        for folder in ("extensions", "rollout_summaries"):
            paths.update(_files(root / folder))
    for admin in admins:
        paths.update(p for p in _files(admin, False) if p.suffix != ".lock")
        _require(admin / "automation.toml" in paths, "missing audit schedule")
    return {str(p): hashlib.sha256(_read(p)[0]).hexdigest() for p in paths}


def _idle(gate, queue, home, skill, admin):
    """Check the installed routing, ledger, health journal and repair directory without writing."""
    config = gate.read_json(skill / RUNTIME)
    ledger = admin / "audit-state.json"
    _require(gate.validate_config(config) == ledger and config["skill_root"] == str(skill)
             and config["memory_root"] == str(home / "memories"), "unexpected runtime paths")
    state = gate.validate_state(gate.read_json(ledger))
    scope = gate.scope_id(config)
    _require(state["scope"] == scope and state["attempt"] is None, "ledger busy or wrong scope")
    health = gate.read_health_state(admin / "memory-health.json",
                                    gate.identity([scope, str(home / "memories_v2")]))
    _require(health["audit_run"]["finished"] is True, "unfinished audit")
    for batch in health["corrections"]["batches"].values():
        _require(not queue.pending(batch), "pending correction")
        if batch.get("verified"):
            _require(isinstance(batch["verified"], dict), "invalid correction record")
    repairs = admin / "memory-repairs"
    _require(repairs.resolve(strict=True) == repairs
             and all(p.name == "native.lock" for p in repairs.iterdir()), "repair evidence present")


def _backup(gate, parent, before, modes, plan):
    """Persist the previous tracked bytes in a unique private sibling of the checkout."""
    folder = Path(tempfile.mkdtemp(dir=parent, prefix="memory-audit-backup-"))
    print(f"Backup directory: {folder}", file=sys.stderr, flush=True)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        _check_acl(fd)
        _require(stat.S_IMODE(os.fstat(fd).st_mode) == 0o700, "backup directory must be private")
    finally:
        os.close(fd)
    subdirs = sorted({folder / Path(name).parent for name in before} - {folder})
    for directory in subdirs:
        directory.mkdir(mode=0o700)
    for name, data in before.items():
        path = folder / name
        with path.open("xb") as stream:
            _check_acl(stream.fileno())
            stream.write(data)
            stream.flush()
            os.fchmod(stream.fileno(), modes[name])
            os.fsync(stream.fileno())
        _require(_read(path, check_acl=True) == (data, modes[name]), "backup verification failed")
    for directory in subdirs:
        gate._sync_directory(directory)
    gate._sync_directory(folder)
    gate.atomic_json(folder / "plan.json", plan)
    gate._sync_directory(parent)
    return folder


def _open_directory(stack, path):
    """Pin an absolute directory component by component without following links."""
    _require(path.is_absolute() and ".." not in path.parts, "expected canonical directory")
    fd = None
    for name in path.parts:
        fd = os.open(name, os.O_SEARCH | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
        stack.callback(os.close, fd)
    return fd


def _swap(left, right):
    """Atomically exchange files in pinned directories, retaining both inodes."""
    flag = 0x00000002  # RENAME_SWAP
    rename = ctypes.CDLL(None, use_errno=True).renameatx_np
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    with ExitStack() as stack:
        src = _open_directory(stack, left.parent)
        dst = _open_directory(stack, right.parent)
        if rename(src, os.fsencode(left.name), dst, os.fsencode(right.name), flag):
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error))


def _compensate(path, temp, staged, new, mode, prior):
    """Exchange a verified publication for its original without a missing-path window.

    Preserve content edits on the original inode. Refuse metadata drift or an
    intervening publication and leave both objects available for inspection.
    """
    _require(_read(path, check_acl=True, expected=staged) == (new, mode),
             f"publication changed, inspect {path}")
    original = _read(temp, check_acl=True, expected=prior)
    _require(original[1] == mode, f"displaced permissions changed, inspect {temp}")
    _swap(temp, path)
    _require(_read(temp, check_acl=True, expected=staged) == (new, mode),
             f"competing publication retained at {temp}")
    _require(_read(path, check_acl=True, expected=prior) == original,
             f"original changed during recovery, inspect {path}")


def _replace(gate, path, old, new, mode, *, recovery, published=None):
    """Publish once, retaining the original even if its writer saves after verification."""
    prior = path.lstat()
    _require(_read(path, check_acl=True, expected=prior) == (old, mode),
             f"conflicting edit {path}")
    slot = Path(tempfile.mkdtemp(dir=recovery, prefix=path.name[:48] + "-"))
    temp = slot / "exchange"
    with temp.open("xb") as stream:
        stream.write(new)
        stream.flush()
        os.fchmod(stream.fileno(), mode)
        os.fsync(stream.fileno())
        _check_acl(stream.fileno())
        staged = os.fstat(stream.fileno())
        _require((prior.st_uid, prior.st_gid) == (staged.st_uid, staged.st_gid),
                 "ownership change requires separate review")
    gate._sync_directory(slot)
    gate._sync_directory(recovery)
    try:
        _require(_read(temp, check_acl=True, expected=staged) == (new, mode),
                 f"staged replacement changed {path}")
        _require(_read(path, check_acl=True, expected=prior) == (old, mode),
                 f"destination changed during staging {path}")
        # Register before the syscall. A signal can arrive before Python resumes.
        # Recovery only replaces a destination still owned by this staged inode.
        if published is not None:
            published[path] = (staged, temp, prior)
        _swap(temp, path)
        try:
            _require(_read(temp, check_acl=True, expected=prior) == (old, mode),
                     f"conflicting edit during exchange {path}")
        except BaseException:
            if published is None:
                _compensate(path, temp, staged, new, mode, prior)
            raise
        gate._sync_directory(path.parent)
        gate._sync_directory(slot)
        _require(_read(path, check_acl=True, expected=staged) == (new, mode),
                 f"published file changed {path}")
        _require(_read(temp, check_acl=True, expected=prior) == (old, mode),
                 f"displaced file changed, inspect {temp}")
    except BaseException:
        print(f"Exchange stopped for {path}, inspect {temp} and {slot}", file=sys.stderr, flush=True)
        raise


def _run(args, repo, home):
    head = _head(repo)
    _require(_read(repo / "tools/release.py")[0] == _git(repo, "show", head + ":tools/release.py"),
             "release script does not match checkout")
    skill = home / "skills" / NAME
    before = _blobs(repo, args.current, head)
    runtime, modes = _inventory(skill, before)
    if args.command == "verify":
        return dict(verified=args.current, tracked=len(before))
    target = _blobs(repo, args.target, head)
    _require(before.keys() == target.keys(), "file additions and removals require separate review")
    changed = sorted(name for name in before if before[name] != target[name])
    _require(changed, "no skill changes")
    order = _git(repo, "merge-base", args.current, args.target).decode().strip()
    _require(order in (args.current, args.target), "revisions must lie on one history")
    action = "install" if order == args.current else "rollback"
    admins = _admins(home, before, args.peer)
    admin = admins[0]
    _require(_admins(home, target, args.peer) == admins, "schedule migration requires separate review")
    _require(not set(changed).intersection("scripts/" + k + ".py" for k in VALIDATORS),
             "validator migration requires separate review")
    gate, queue = _installed_gate(before)
    _require(repo.parent.stat().st_dev == skill.stat().st_dev, "recovery must be on the skill volume")
    guard = _protected(home, admins)
    plan = dict(action=action, head=head, current=args.current, target=args.target, changed=changed,
                protected=gate.identity(guard), modes=modes, runtime=hashlib.sha256(runtime[0]).hexdigest(),
                runtime_mode=runtime[1])
    token = gate.identity(plan)

    def check(expected):
        """Recheck mutable inputs, including installed runtime and permissions."""
        _require(_head(repo) == head, "checkout changed")
        _require(_inventory(skill, expected) == (runtime, modes), "runtime or modes changed")
        _idle(gate, queue, home, skill, admin)
        _require(_protected(home, admins) == guard, "protected files changed")

    check(before)
    if args.command == "preflight":
        return dict(action=action, head=head, current=args.current, target=args.target,
                    changed=changed, plan=token)
    _require(args.command == action and token == args.plan, "wrong direction or stale plan")
    with gate.locked(admin / "memory-repairs/native.json"), gate.locked(
            admin / "memory-health.json"), gate.locked(admin / "audit-state.json"):
        check(before)
        folder = _backup(gate, repo.parent, before, modes, plan)
        check(before)
        published = {}
        try:
            for name in changed:
                _replace(gate, skill / name, before[name], target[name], modes[name],
                         recovery=folder, published=published)
            check(target)
            for path, (staged, displaced, prior) in published.items():
                name = str(path.relative_to(skill))
                _require(_read(path, check_acl=True, expected=staged) == (target[name], modes[name]),
                         f"late edit to publication {path}")
                _require(_read(displaced, check_acl=True, expected=prior) == (before[name], modes[name]),
                         f"late edit in recovery, inspect {displaced}")
        except BaseException as failure:
            conflicts = []
            for path in reversed(published):
                name = str(path.relative_to(skill))
                staged, displaced, prior = published[path]
                try:
                    # A failed swap may never have published. Only reclaim our inode.
                    if os.path.samestat(path.lstat(), staged):
                        _compensate(path, displaced, staged, target[name], modes[name], prior)
                        gate._sync_directory(path.parent)
                        gate._sync_directory(displaced.parent)
                    _require(_read(path, check_acl=True, expected=prior) == (before[name], modes[name]),
                             "concurrent edit")
                except Exception as error:
                    conflicts.append(f"{name} ({type(error).__name__}: {error}, inspect {displaced})")
            if conflicts:
                raise ValueError(f"{type(failure).__name__}: {failure}; restore incomplete or concurrent "
                                 f"edits retained, inspect {folder} and {conflicts}") from failure
            _require(_inventory(skill, before) == (runtime, modes), "restore verification failed")
            raise
    return dict(action=action, verified=args.target, changed=changed, backup=str(folder))


def main(argv=None):
    """Run the fixed local CLI, returning nonzero on conflicts or incomplete verification."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("verify", "preflight", "install", "rollback"):
        sub = commands.add_parser(command, allow_abbrev=False)
        sub.add_argument("current")
        if command != "verify":
            sub.add_argument("target")
            sub.add_argument("--peer", action="append", default=[], metavar="UUID")
        if command in ("install", "rollback"):
            sub.add_argument("--plan", required=True)
    args = parser.parse_args(argv)
    try:
        repo = Path.home() / "Documents/Example" / NAME
        _require(Path(__file__).resolve() == repo / "tools/release.py", "unexpected tool location")
        print(json.dumps(_run(args, repo, Path.home() / ".codex"), sort_keys=True))
        return 0
    except Exception as error:
        print(f"Release stopped: {type(error).__name__}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
