"""One PostgreSQL statement gives the entire file a single MVCC snapshot."""

from sqlalchemy import Engine, text

from dita import structurally_complete
from silver_queries import EXACT_VERSION, TRIP, page


_FILE = TRIP + """
, evidence AS (
    SELECT * FROM links WHERE finding IS NULL
), unresolved AS (
    SELECT * FROM links WHERE finding IS NOT NULL
)
SELECT id, source, trip_reference, (SELECT count(*) FROM covered) AS covered_orders,
       {pages}
FROM transport_trips WHERE id=:key
"""

# Only fixed internal identifiers enter SQL. Aggregate after LIMIT, even on
# an empty page, and count separately so offsets cannot change completeness.
_LINK_SORT = "status_event_id, reference_position, asn_id, asn_line_number"
_SORT = {"events": "event_time, id", "orders": "id", "asns": "id",
         "evidence": _LINK_SORT, "unresolved": _LINK_SORT}


_QUERY = text(_FILE.format(pages=", ".join(page(k, v) for k, v in _SORT.items())))


def get_file(engine: Engine, key: int, **paging: int) -> dict | None:
    with engine.connect() as conn:
        row = conn.execute(_QUERY, {"key": key, "version": EXACT_VERSION, **paging}).mappings().one_or_none()
    if row is None:
        return None
    complete = structurally_complete(
        events=row["events"]["total"], orders=row["orders"]["total"],
        covered=row["covered_orders"], unresolved=row["unresolved"]["total"],
    )
    return dict(row) | {"complete": complete}
