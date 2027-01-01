"""Deterministic encoding for synthetic release plans and state."""

import hashlib
import json


def canonical(value):
    """Encode a JSON value with stable key order across CLI processes."""
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def identity(value):
    """Return the SHA-256 digest of the fixture's canonical JSON bytes."""
    return hashlib.sha256(canonical(value)).hexdigest()
