"""Minimal ledger records for the release CLI's idle checks."""

from source_snapshot import identity


def scope_id(config):
    """Bind a fixture ledger to its runtime paths."""
    return identity(config)


def validate_state(state):
    """Require the scope and attempt fields consumed by the release tool."""
    if set(state) != {"scope", "attempt"} or not isinstance(state["scope"], str):
        raise ValueError("invalid fixture ledger")
    return state
