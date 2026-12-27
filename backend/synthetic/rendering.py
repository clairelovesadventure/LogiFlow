"""Render clean graph nodes into independent message envelopes."""

from .config import stream
from .scenarios import Trip, opaque


def render(config: dict, trips: list[Trip]) -> dict[str, dict]:
    envelopes = stream(config, "messages")
    messages = {}

    def add(key: str, kind: str, source: str, **fields) -> None:
        messages[key] = dict(type=kind, source=source, message_id=opaque(envelopes), **fields)

    for t in trips:
        date = t.instant.date().isoformat()
        refs = []
        for order in t.orders:
            add(order, "T1", t.issuer, order_number=order, supplier_code=t.supplier,
                plant_code=t.plant, dispatch_date=date,
                lines=[dict(line_number=str(i), part_number=p) for i, p in enumerate(t.parts, 1)])
            refs.append(dict(order_number=order, order_source=t.issuer))
        add(t.event, "STATUS", t.carrier, event_id=t.event, trip_reference=t.reference,
            event_type="PICKUP", event_time=t.instant.isoformat(), order_references=refs)
        for a in t.advices:
            line = dict(line_number="01", part_number=t.parts[-1], unit=t.unit, quantity=str(a.quantity))
            if a.scoped:
                line["order_reference"] = dict(order_number=a.target, order_source=t.issuer,
                                               line_number=str(len(t.parts)))
            add(a.number, "ASN", a.supplier, advice_number=a.number, supplier_code=a.supplier,
                plant_code=t.plant, dispatch_date=date, lines=[line])
    return messages
