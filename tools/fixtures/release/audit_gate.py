"""Test double for the pinned release validator. Use only with synthetic data."""

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import tempfile

import ledger_queue
from source_snapshot import canonical, identity

# Re-export the ledger checks that release._idle calls through the gate module.
scope_id = ledger_queue.scope_id
validate_state = ledger_queue.validate_state


def read_json(path):
    """Decode a fixture file without modifying it."""
    return json.loads(path.read_bytes())


def validate_config(config):
    """Require absolute fixture paths and return the configured ledger path."""
    for key in ("state_path", "skill_root", "memory_root"):
        if not Path(config[key]).is_absolute():
            raise ValueError("invalid fixture path")
    return Path(config["state_path"])


def read_health_state(path, scope):
    """Reject corrupt health envelopes and records from another fixture."""
    envelope = read_json(path)
    data = envelope["data"]
    if identity(data) != envelope["digest"] or data["scope"] != scope:
        raise ValueError("invalid fixture health record")
    return data


@contextmanager
def locked(path):
    """Hold a real, nonblocking advisory lock until the stream closes."""
    with path.with_suffix(".lock").open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("gate_busy") from error
        yield


def _sync_directory(folder):
    """Flush directory changes at the publication and recovery boundaries."""
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_json(path, value):
    """Publish the synthetic backup plan with a same-directory rename."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(canonical(value))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, path)
    _sync_directory(path.parent)
