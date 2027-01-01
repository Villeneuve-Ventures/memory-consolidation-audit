"""Copy tiny, synthetic SQLite databases with one retry on content changes."""

from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
import shutil
import sqlite3
import tempfile


class SnapshotError(Exception):
    """The synthetic databases changed during both copy attempts."""


def _copy_database_file(source, destination, stamp, budget):
    """Expose the command's write-injection point while copying real SQLite bytes."""
    shutil.copyfile(source, destination)


@contextmanager
def snapshot(databases):
    """Yield connections to a stable scratch copy or raise before any query."""
    files = [file for db in databases for file in (db, db.with_name(db.name + "-wal"))]
    for _ in range(2):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            before = {path: path.read_bytes() for path in files}
            for path in files:
                _copy_database_file(path, Path(tmp) / path.name, before[path], None)
            if any(path.read_bytes() != data or (Path(tmp) / path.name).read_bytes() != data
                   for path, data in before.items()):
                continue
            yield [stack.enter_context(closing(sqlite3.connect(Path(tmp) / db.name)))
                   for db in databases]
            return
    raise SnapshotError("database-snapshot-changed")
