"""One PostgreSQL statement gives the entire file a single MVCC snapshot."""

from sqlalchemy import Engine, text

from dita import structurally_complete


# Start from canonical assertions so missing decisions cannot disappear from
# the all-lines test. A scoped lookup can locate a finding but never grant a link.
_FILE = """
WITH assertions AS (
    SELECT e.trip_id, e.id AS status_event_id, r.position AS reference_position,
           NULL::bigint AS asn_id, NULL::text AS asn_line_number,
           r.order_source, r.order_number, NULL::text AS order_line_number,
           e.plant_code, NULL::text AS supplier_code, NULL::text AS part_number
    FROM transport_status_events e
    JOIN status_order_references r ON r.status_event_id=e.id
    UNION ALL
    SELECT NULL, NULL, NULL, a.id, l.line_number,
           l.order_source, l.order_number, l.order_line_number,
           a.plant_code, a.supplier_code, l.part_number
    FROM despatch_advices a JOIN despatch_advice_lines l ON l.asn_id=a.id
), checked AS (
    SELECT r.trip_id, r.status_event_id, r.reference_position, r.asn_id, r.asn_line_number,
           d.id AS decision_id, d.rule_version, d.outcome, d.reason,
           d.observed_order_id, d.target_line_number, o.id AS order_id,
           CASE WHEN d.id IS NULL THEN 'missing_decision'
                WHEN d.outcome <> 'matched' THEN d.reason
                -- Legacy decisions may predate the scoped constraints in 0007.
                WHEN d.target_order_id=o.id AND d.reason='exact_reference'
                 AND d.rule_version=:version
                 AND (r.plant_code IS NULL OR r.plant_code=o.plant_code)
                 AND d.evidence = jsonb_build_object(
                     'order_source', o.source, 'order_number', o.order_number,
                     'plant_code', r.plant_code,
                     'observed', jsonb_build_object('plant_code', o.plant_code)
                 ) || CASE WHEN r.asn_id IS NULL THEN jsonb_build_object() ELSE jsonb_build_object(
                     'order_line_number', l.line_number, 'supplier_code', r.supplier_code,
                     'part_number', r.part_number, 'observed', jsonb_build_object(
                         'plant_code', o.plant_code, 'supplier_code', o.supplier_code,
                         'line_number', l.line_number, 'part_number', l.part_number
                     )
                 ) END
                 AND (r.asn_id IS NULL OR (
                     d.target_line_number=l.line_number AND r.supplier_code=o.supplier_code
                     AND r.part_number=l.part_number
                 )) THEN NULL
                ELSE 'inconsistent_decision' END AS issue
    FROM assertions r
    LEFT JOIN current_matching_decisions d
      ON d.kind=CASE WHEN r.asn_id IS NULL THEN 'STATUS' ELSE 'ASN' END
     AND coalesce(d.status_event_id,d.asn_id)=coalesce(r.status_event_id,r.asn_id)
     AND coalesce(d.reference_position::text,d.asn_line_number)
         =coalesce(r.reference_position::text,r.asn_line_number)
    LEFT JOIN transport_orders o ON o.source=r.order_source AND o.order_number=r.order_number
    LEFT JOIN transport_order_lines l ON l.order_id=o.id AND l.line_number=r.order_line_number
), ownership AS (
    -- Count distinct trips globally before selecting the requested trip.
    SELECT order_id, count(DISTINCT trip_id) AS trips, bool_or(trip_id=:key) AS local_trip
    FROM checked WHERE status_event_id IS NOT NULL AND issue IS NULL
    GROUP BY order_id
), relevant_asns AS (
    SELECT DISTINCT c.asn_id FROM checked c JOIN ownership g USING (order_id)
    WHERE c.asn_id IS NOT NULL AND g.local_trip
), scoped AS (
    SELECT c.*, CASE WHEN c.issue IS NOT NULL THEN c.issue
                     WHEN g.trips>1 THEN 'multiple_trips'
                     WHEN g.trips IS NULL THEN 'ungrouped_order'
                     WHEN NOT g.local_trip THEN 'different_trip' END AS blocker
    FROM checked c LEFT JOIN ownership g USING (order_id)
    WHERE c.trip_id=:key OR c.asn_id IN (SELECT asn_id FROM relevant_asns)
), accepted AS (
    SELECT asn_id FROM scoped WHERE asn_id IS NOT NULL
    GROUP BY asn_id HAVING bool_and(blocker IS NULL)
), covered AS (
    SELECT DISTINCT order_id FROM scoped JOIN accepted USING (asn_id)
), creators AS (
    SELECT m.order_id, m.asn_id, m.status_event_id, s.id AS submission_id, s.artifact_id
    FROM logical_messages m JOIN submissions s ON s.logical_message_id=m.id
    WHERE s.status='created'
), events AS (
    SELECT e.id, e.event_id, e.event_time, e.event_type, s.submission_id, s.artifact_id
    FROM transport_status_events e JOIN creators s ON s.status_event_id=e.id
    WHERE e.trip_id=:key
), orders AS (
    SELECT o.id, o.source, o.order_number, s.submission_id, s.artifact_id,
           c.order_id IS NOT NULL AS covered
    FROM ownership g JOIN transport_orders o ON o.id=g.order_id
    JOIN creators s ON s.order_id=o.id LEFT JOIN covered c ON c.order_id=o.id
    WHERE g.local_trip AND g.trips=1
), asns AS (
    SELECT a.id, a.source, a.advice_number, s.submission_id, s.artifact_id
    FROM accepted x JOIN despatch_advices a ON a.id=x.asn_id
    JOIN creators s ON s.asn_id=a.id
), links AS (
    SELECT c.status_event_id, c.reference_position, c.asn_id, c.asn_line_number,
           c.decision_id, c.rule_version, c.outcome, c.reason, c.observed_order_id,
           c.target_line_number, s.submission_id, s.artifact_id,
           o.submission_id AS observed_submission_id, o.artifact_id AS observed_artifact_id,
           coalesce(c.blocker, CASE WHEN c.asn_id IS NOT NULL AND a.asn_id IS NULL
                                    THEN 'incomplete_asn' END) AS finding
    FROM scoped c LEFT JOIN accepted a USING (asn_id)
    JOIN creators s ON coalesce(s.status_event_id,s.asn_id)=coalesce(c.status_event_id,c.asn_id)
                   AND (s.asn_id IS NULL)=(c.asn_id IS NULL)
    LEFT JOIN creators o ON o.order_id=c.observed_order_id
), evidence AS (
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


def _page(name: str, sort: str) -> str:
    return f"""
        json_build_object('total', (SELECT count(*) FROM {name}),
                          'limit', CAST(:{name}_limit AS integer),
                          'offset', CAST(:{name}_offset AS bigint),
                          'items', ARRAY(SELECT row_to_json(p) FROM (
                              SELECT * FROM {name} ORDER BY {sort}
                              LIMIT :{name}_limit OFFSET :{name}_offset
                          ) p)) AS {name}
    """


_QUERY = text(_FILE.format(pages=", ".join(_page(k, v) for k, v in _SORT.items())))


def get_file(engine: Engine, key: int, **paging: int) -> dict | None:
    with engine.connect() as conn:
        row = conn.execute(_QUERY, {"key": key, "version": "exact.v1", **paging}).mappings().one_or_none()
    if row is None:
        return None
    complete = structurally_complete(
        events=row["events"]["total"], orders=row["orders"]["total"],
        covered=row["covered_orders"], unresolved=row["unresolved"]["total"],
    )
    return dict(row) | {"complete": complete}
