"""Explicit, advisory Silver ranking refresh and snapshot reads."""

import json
from dataclasses import asdict, dataclass
from hashlib import sha256

from sqlalchemy import Connection, Engine, text

from matching import RULE_VERSION, Order, Reference
from matching_store import lock_matching
from ranking import MAX_CANDIDATES, POLICY_VERSION, Candidate, RankingInput, rank

# Keep rows with missing or ambiguous provenance visible to the adapter.
# Filtering them out would let an incomplete pool appear uniquely ranked.
_CREATORS = """
    SELECT m.order_id, m.asn_id, m.status_event_id,
           min(s.id) AS submission_id, min(s.artifact_id) AS artifact_id
    FROM logical_messages m JOIN submissions s ON s.logical_message_id=m.id
    WHERE s.status='created'
    GROUP BY m.order_id, m.asn_id, m.status_event_id HAVING count(*)=1
"""

_SOURCE = f"""
    SELECT d.id AS decision_id, d.kind, d.rule_version, d.outcome, d.reason, d.evidence,
           d.conflict_order_id, d.asn_id, d.asn_line_number, d.status_event_id, d.reference_position,
           a.advice_number, l.position, e.event_id, coalesce(a.source,e.source) AS issuer,
           coalesce(l.order_source,r.order_source) AS order_source,
           coalesce(l.order_number,r.order_number) AS order_number,
           coalesce(a.plant_code,e.plant_code) AS plant_code, l.order_line_number,
           a.supplier_code, l.part_number, a.dispatch_date,
           c.submission_id AS source_submission_id, c.artifact_id AS source_artifact_id
    FROM current_matching_decisions d
    LEFT JOIN despatch_advices a ON a.id=d.asn_id
    LEFT JOIN despatch_advice_lines l ON l.asn_id=a.id AND l.line_number=d.asn_line_number
    LEFT JOIN transport_status_events e ON e.id=d.status_event_id
    LEFT JOIN status_order_references r ON r.status_event_id=e.id AND r.position=d.reference_position
    LEFT JOIN ({_CREATORS}) c ON c.asn_id=a.id OR c.status_event_id=e.id
    WHERE d.rule_version=:rule AND d.outcome<>'matched'
"""


def _pool(conn: Connection, ref: Reference) -> list[dict]:
    # Only fixed SQL fragments. Apply every observed hard constraint before LIMIT.
    asn = ref.kind == "ASN"
    columns = ("o.supplier_code, o.dispatch_date, t.line_number, t.part_number" if asn else
               "NULL AS supplier_code, NULL AS dispatch_date, NULL AS line_number, NULL AS part_number")
    join = "JOIN transport_order_lines t ON t.order_id=o.id" if asn else ""
    fields = {"order_source": "o.source", "order_number": "o.order_number", "plant_code": "o.plant_code"}
    if asn:
        fields.update(supplier_code="o.supplier_code", part_number="t.part_number",
                      order_line_number="t.line_number")
    filters = [f"{column}=:{name}" for name, column in fields.items() if getattr(ref, name) is not None]
    query = text(f"""
        WITH pool AS (
            SELECT o.id AS target_order_id, o.source, o.order_number, o.plant_code, {columns}
            FROM transport_orders o {join}
            WHERE {' AND '.join(filters)}
            ORDER BY o.source, o.order_number, line_number LIMIT :bound
        )
        SELECT p.*, c.submission_id AS target_submission_id, c.artifact_id AS target_artifact_id
        FROM pool p LEFT JOIN ({_CREATORS}) c ON c.order_id=p.target_order_id
        ORDER BY p.source, p.order_number, p.line_number
    """)
    return [dict(row) for row in conn.execute(query, dict(asdict(ref), bound=MAX_CANDIDATES+1)).mappings()]


def _json(value: object) -> str:
    return json.dumps(value, default=str, sort_keys=True, separators=(",", ":"))


@dataclass
class _Inputs:
    source: dict
    request: RankingInput
    mode: str
    targets: list[dict]

    def fingerprint(self) -> str:
        data = _json([POLICY_VERSION, self.source, self.mode, self.targets])
        return sha256(data.encode()).hexdigest()


def _inputs(conn: Connection, decision_id: int) -> _Inputs | None:
    row = conn.execute(text(_SOURCE + " AND d.id=:id"),
                       {"id": decision_id, "rule": RULE_VERSION}).mappings().one_or_none()
    return _source_inputs(conn, dict(row)) if row else None


def _source_inputs(conn: Connection, row: dict) -> _Inputs | None:
    if row["source_submission_id"] is None:
        return None
    ref = Reference(row["kind"], row["order_source"], row["order_number"], row["plant_code"],
                    row["order_line_number"], row["supplier_code"], row["part_number"])
    request = RankingInput(ref, row["dispatch_date"], row["outcome"], row["reason"])
    if rank(request, ()).outcome != "no_candidates":
        return _Inputs(row, request, "skipped", [])
    targets = _pool(conn, ref)
    if any(t["target_submission_id"] is None for t in targets):
        return None
    return _Inputs(row, request, "line" if row["kind"] == "ASN" else "order", targets)


def _insert(conn: Connection, inputs: _Inputs, fingerprint: str) -> int:
    pool = {}
    for t in inputs.targets:
        order = Order(t["source"], t["order_number"], t["plant_code"], t["supplier_code"],
                      t["line_number"], t["part_number"])
        pool[Candidate(order, t["dispatch_date"])] = t
    result = rank(inputs.request, tuple(pool))
    params = dict(inputs.source, snapshot=_json(inputs.source), policy=POLICY_VERSION,
                  fingerprint=fingerprint, mode=inputs.mode, outcome=result.outcome, reason=result.reason,
                  size=len(pool), count=len(result.ranked), score=result.top_score, ties=result.top_tie_count)
    evaluation_id = conn.scalar(text("""
        INSERT INTO candidate_evaluations (
            decision_id, kind, rule_version, asn_id, asn_line_number, status_event_id, reference_position,
            source_submission_id, source_artifact_id, source_snapshot, policy_version, fingerprint,
            retrieval_mode, outcome, reason, pool_size, candidate_count, top_score, top_tie_count)
        VALUES (:decision_id, :kind, :rule_version, :asn_id, :asn_line_number, :status_event_id,
            :reference_position, :source_submission_id, :source_artifact_id, CAST(:snapshot AS jsonb),
            :policy, :fingerprint, :mode, :outcome, :reason, :size, :count, :score, :ties)
        RETURNING id
    """), params)
    records = []
    for position, item in enumerate(result.ranked, 1):
        target = pool[item.candidate]
        records.append(dict(target, parent=evaluation_id, kind=inputs.request.reference.kind,
                            position=position, snapshot=_json(target), score=item.score,
                            rank=item.rank, evidence=_json([asdict(e) for e in item.evidence])))
    if records:
        conn.execute(text("""
            INSERT INTO match_candidates (
                evaluation_id, kind, display_position, target_order_id, target_line_number,
                target_submission_id, target_artifact_id, target_snapshot, score, semantic_rank, evidence)
            VALUES (:parent, :kind, :position, :target_order_id, :line_number,
                :target_submission_id, :target_artifact_id, CAST(:snapshot AS jsonb),
                :score, :rank, CAST(:evidence AS jsonb))
        """), records)
    return evaluation_id


def _read(conn: Connection, evaluation_id: int) -> dict | None:
    params = {"id": evaluation_id}
    header = conn.execute(text("SELECT * FROM candidate_evaluations WHERE id=:id"), params).mappings().first()
    if header is None:
        return None
    rows = conn.execute(text("""
        SELECT * FROM match_candidates WHERE evaluation_id=:id ORDER BY display_position
    """), params).mappings()
    return dict(header, candidates=[dict(row) for row in rows])


class UnknownDecision(ValueError):
    """The supplied decision identity does not exist."""


class Unavailable(ValueError):
    """Known assertion without a usable evaluation."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _require_decision(conn: Connection, decision_id: int) -> None:
    if not conn.scalar(text("SELECT 1 FROM matching_decisions WHERE id=:id"), {"id": decision_id}):
        raise UnknownDecision()


def _required_inputs(conn: Connection, decision_id: int) -> _Inputs:
    inputs = _inputs(conn, decision_id)
    if inputs is not None:
        return inputs
    _require_decision(conn, decision_id)
    outcome = conn.scalar(text("SELECT outcome FROM current_matching_decisions WHERE id=:id"),
                          {"id": decision_id})
    if outcome is None:
        raise Unavailable("decision_not_current")
    if outcome == "matched":
        raise Unavailable("decision_already_matched")
    raise Unavailable("evaluation_inputs_unavailable")


_LATEST = """
    SELECT id, fingerprint, outcome FROM candidate_evaluations
    WHERE decision_id={decision} AND policy_version=:policy ORDER BY id DESC LIMIT 1
"""


def current_counts(conn: Connection) -> tuple[int, int]:
    """Stream only evaluated current decisions. Rebuild the same bounded input pool as lookup_current."""
    query = text(f"""
        SELECT src.*, latest.fingerprint AS stored_fingerprint, latest.outcome AS evaluation_outcome
        FROM ({_SOURCE}) src
        CROSS JOIN LATERAL ({_LATEST.format(decision="src.decision_id")}) latest
    """).execution_options(yield_per=32)
    total = ambiguous = 0
    with conn.execute(query, {"rule": RULE_VERSION, "policy": POLICY_VERSION}) as rows:
        for row in rows:
            # Evaluation columns are not part of the source fingerprint.
            source = dict(row._mapping)
            stored = source.pop("stored_fingerprint")
            outcome = source.pop("evaluation_outcome")
            inputs = _source_inputs(conn, source)
            if inputs is None or inputs.fingerprint() != stored:
                continue
            total += 1
            ambiguous += outcome == "ambiguous"
    return total, ambiguous


def _latest(conn: Connection, decision_id: int, fingerprint: str) -> int:
    row = conn.execute(text(_LATEST.format(decision=":id")),
                       {"id": decision_id, "policy": POLICY_VERSION}).first()
    if not row:
        raise Unavailable("not_evaluated")
    if row.fingerprint != fingerprint:
        raise Unavailable("stale_evaluation")
    return row.id


def refresh(engine: Engine, decision_id: int) -> dict:
    """Serialize with canonical matching and commit the entire evaluation together."""
    with engine.begin() as conn:
        lock_matching(conn)
        inputs = _required_inputs(conn, decision_id)
        fingerprint = inputs.fingerprint()
        try:
            evaluation_id = _latest(conn, decision_id, fingerprint)
        except Unavailable:
            evaluation_id = _insert(conn, inputs, fingerprint)
        return _read(conn, evaluation_id)


def lookup_current(engine: Engine, decision_id: int) -> dict:
    """Classify and load a current evaluation in one snapshot."""
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
        inputs = _required_inputs(conn, decision_id)
        evaluation_id = _latest(conn, decision_id, inputs.fingerprint())
        return _read(conn, evaluation_id)


def current(engine: Engine, decision_id: int) -> dict | None:
    try:
        return lookup_current(engine, decision_id)
    except (Unavailable, UnknownDecision):
        return None


def historical(engine: Engine, evaluation_id: int) -> dict | None:
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
        return _read(conn, evaluation_id)


def history(engine: Engine, decision_id: int, limit: int = 50, offset: int = 0) -> list[dict]:
    """Evaluation headers across exact decision versions for the same assertion."""
    if not 1 <= limit <= 200 or not 0 <= offset < 2**63:
        raise ValueError("Invalid history page")
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
        _require_decision(conn, decision_id)
        rows = conn.execute(text("""
            SELECT e.* FROM candidate_evaluations e JOIN matching_decisions d ON d.id=:id
            WHERE (e.asn_id=d.asn_id AND e.asn_line_number=d.asn_line_number)
               OR (e.status_event_id=d.status_event_id AND e.reference_position=d.reference_position)
            ORDER BY e.id DESC LIMIT :limit OFFSET :offset
        """), {"id": decision_id, "limit": limit, "offset": offset}).mappings()
        return [dict(row) for row in rows]
