"""Synthetic cost target for the public command tests. No live usage reader."""

import source_snapshot as ss
from test_study import DATABASES


def read_usage():
    """Require the diagnostic to supply its synthetic usage record."""
    raise RuntimeError("missing synthetic usage record")


def observations(home, state, history, scheduler):
    """Attribute one synthetic record through the diagnostic's observation hook."""
    return read_usage()


def report(config, now):
    """Return the injected record's total after capturing all fixture databases."""
    with ss.snapshot([config / name for name in DATABASES]) as databases:
        usage = observations(config, *databases)
        return {"last_7d": {"total": usage[1]}}
