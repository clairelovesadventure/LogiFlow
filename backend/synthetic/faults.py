"""Inject at most one fault per affected instance."""

from copy import deepcopy
from dataclasses import dataclass

from .config import LINE_FAULTS, encode, stream
from .scenarios import Trip, opaque


@dataclass
class Instance:
    canonical: str
    kind: str
    raw: bytes
    after: set[str]
    observable: str
    replay_of: str | None = None


REFERENCE = ["lines", 0, "order_reference"]
EXPECTATIONS = {
    "missing_field": (["plant_code"], "required"),
    "invalid_quantity": (["lines", 0, "quantity"], "invalid_quantity"),
    "invalid_timestamp": (["event_time"], "invalid_event_time"),
    "unknown_issuer": (REFERENCE + ["order_source"], "unknown_scope"),
    "contradiction": (REFERENCE, "incompatible_order"),
    "malformed": ([], "invalid_json"),
    "out_of_order": (["order_references", 1], "pending_then_explicit"),
    "duplicate": ([], "duplicate"),
}


def inject(config: dict, trips: list[Trip], clean: dict) -> tuple[dict[str, Instance], list]:
    rng = stream(config, "faults")
    ids = stream(config, "instances")
    counts = config["faults"]
    handles = {key: opaque(ids) for key in clean}
    instances = {}
    ledger = []

    def record(handle: str, fault: str) -> str:
        path, outcome = EXPECTATIONS[fault]
        ledger.append(dict(instance=handle, fault=fault, location=path, expected=outcome))
        return outcome

    selected = {}
    events = [t.event for t in trips]
    rng.shuffle(events)
    for fault in ("invalid_timestamp", "out_of_order"):
        for _ in range(counts[fault]):
            selected[events.pop()] = fault

    # Keep one complete split shipment observable, preferably on a delayed trip.
    protected = next((k for k in selected if selected[k] == "out_of_order"), trips[0].event)
    scoped = [a.number for t in trips if t.event != protected for a in t.advices if a.scoped]
    rng.shuffle(scoped)
    for fault in LINE_FAULTS:
        for _ in range(counts[fault]):
            selected[scoped.pop()] = fault

    for index, t in enumerate(trips):
        first, second = [handles[o] for o in t.orders]
        for order in t.orders:
            instances[handles[order]] = Instance(order, "T1", encode(clean[order]), set(), "valid")

        event = deepcopy(clean[t.event])
        after = {first, second}
        handle = handles[t.event]
        outcome = "explicit"
        if fault := selected.get(t.event):
            outcome = record(handle, fault)
            if fault == "invalid_timestamp":
                event["event_time"] = "invalid"
            else:
                after.remove(second)
                instances[second].after.add(handle)
        instances[handle] = Instance(t.event, "STATUS", encode(event), after, outcome)

        for a in t.advices:
            handle = handles[a.number]
            msg = deepcopy(clean[a.number])
            line = msg["lines"][0]
            after = {first, second}
            outcome = "explicit" if a.scoped else "ambiguous" if a.target else "unmatched"
            fault = selected.get(a.number)
            if fault:
                outcome = record(handle, fault)
            if fault == "missing_field":
                del msg["plant_code"]
            elif fault == "invalid_quantity":
                line["quantity"] = "0"
            elif fault == "unknown_issuer":
                del line["order_reference"]["order_source"]
            elif fault == "contradiction":
                # A real scoped line with incompatible supplier, plant and part.
                other = trips[(index + 1) % len(trips)]
                line["order_reference"].update(order_source=other.issuer, order_number=other.orders[0])
                after.add(handles[other.orders[0]])
            raw = encode(msg)
            if fault == "malformed":
                raw = raw[:-2]  # remove the closing brace and newline
            instances[handle] = Instance(a.number, "ASN", raw, after, outcome)

    orders = [o for t in trips for o in t.orders]
    for key in rng.sample(orders, counts["duplicate"]):
        handle = opaque(ids)
        original = handles[key]
        instances[handle] = Instance(key, "T1", instances[original].raw, {original},
                                     record(handle, "duplicate"), original)
    return instances, ledger


def arrivals(config: dict, instances: dict[str, Instance]) -> list[str]:
    """Seeded topological order keeps replays and delayed targets in sequence."""
    rng = stream(config, "arrival")
    pending = set(instances)
    result = []
    while pending:
        ready = sorted(k for k in pending if instances[k].after.isdisjoint(pending))
        if not ready:
            raise ValueError("cyclic arrival constraints")
        key = rng.choice(ready)
        pending.remove(key)
        result.append(key)
    return result
