"""Structural policy for a Silver Digital Transport File."""


def structurally_complete(*, events: int, orders: int, covered: int, unresolved: int) -> bool:
    """Counts describe the whole trip. Blocking conflicts are unresolved findings."""
    return events > 0 and orders > 0 and covered == orders and unresolved == 0
