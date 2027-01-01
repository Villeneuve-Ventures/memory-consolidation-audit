"""Synthetic batches used to exercise the release tool's pending-work guard."""


def pending(batch):
    """Keep unverified work pending unless displaced and retired."""
    retired = batch.get("displaced") and (batch.get("automatic") or batch.get("superseded_by"))
    return not (batch.get("verified") or retired)
