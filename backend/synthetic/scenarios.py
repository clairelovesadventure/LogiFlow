"""Clean facts. A supplier also issues its own despatch advices."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from random import Random

from .config import stream


def opaque(rng: Random) -> str:
    return f"{rng.getrandbits(128):032x}"


@dataclass(frozen=True)
class Advice:
    number: str
    supplier: str
    target: str | None
    scoped: bool
    quantity: Decimal


@dataclass(frozen=True)
class Trip:
    reference: str
    carrier: str
    event: str
    instant: datetime
    issuer: str
    orders: tuple[str, str]
    supplier: str
    plant: str
    parts: tuple[str, ...]
    unit: str
    advices: tuple[Advice, ...]


def construct(config: dict) -> list[Trip]:
    entities = stream(config, "entities")
    events = stream(config, "events")
    clock = datetime.fromisoformat(config["clock"])
    mixed = config["family"] == "mixed-material"

    def code() -> str:
        return opaque(entities)

    trips = []
    for _ in range(config["trips"]):
        orders = (code(), code())
        supplier = code()
        instant = clock + timedelta(seconds=events.randrange(30 * 86400))
        split_order = entities.choice(orders)

        def advice(target: str | None, scoped: bool) -> Advice:
            quantity = Decimal(events.randint(1, 9000)).scaleb(-3 if mixed else 0)
            return Advice(code(), supplier if target else code(), target, scoped, quantity)

        trips.append(Trip(
            code(), code(), code(), instant, code(), orders, supplier, code(),
            (code(), code()) if mixed else (code(),), "KG" if mixed else "PCE",
            (advice(split_order, True), advice(split_order, True),
             advice(entities.choice(orders), False), advice(None, False)),
        ))
    return trips


def truth(trips: list[Trip]) -> dict:
    """Label canonical entities before assigning envelopes or applying faults."""
    events, lines, totals = {}, {}, []
    for t in trips:
        events[t.event] = dict(carrier=t.carrier, trip=t.reference, issuer=t.issuer,
                               orders=list(t.orders), instant=t.instant.isoformat())
        for a in t.advices:
            lines[a.number] = dict(
                supplier=a.supplier, line="01", part=t.parts[-1], quantity=str(a.quantity),
                unit=t.unit, trip=t.reference if a.target else None,
                issuer=t.issuer if a.target else None, order=a.target,
                order_line=str(len(t.parts)) if a.target else None,
                evidence="explicit" if a.scoped else "ambiguous" if a.target else "unmatched",
            )
        for order in t.orders:
            total = sum((a.quantity for a in t.advices if a.target == order), Decimal(0))
            totals.append(dict(issuer=t.issuer, order=order, line=str(len(t.parts)),
                               part=t.parts[-1], unit=t.unit, quantity=str(total)))
    return dict(events=events, advice_lines=lines, despatched_totals=totals)
