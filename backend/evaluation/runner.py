"""Run exact matching from an input-only delivery. No label or scoring imports."""

import argparse
import platform
from contextlib import contextmanager
from math import ceil
from time import perf_counter_ns
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, event, text

from database import database_engine
from matching import RULE_VERSION
from persistence import submit_asn, submit_status, submit_t1

from .artifacts import (
    BACKEND, RESULTS, ROOT, ROUTES, candidate_inventory, checksums, digest, encode,
    identifier, inputs, require, stage, write,
)

SERVICES = {"T1": submit_t1, "STATUS": submit_status, "ASN": submit_asn}


def source_identity(candidates: bool = False) -> str:
    # Hash actual runtime sources, including uncommitted changes. Do not walk
    # unrelated generator, scoring, fixture or configuration directories.
    names = ("database.py", "matching.py", "matching_store.py", "message_input.py",
             "persistence.py", "t1.py", "status.py", "status_store.py", "asn.py",
             "asn_store.py", "evaluation/__init__.py", "evaluation/runner.py",
             "evaluation/artifacts.py", "alembic.ini", "uv.lock")
    if candidates:
        names += ("ranking.py", "ranking_store.py", "evaluation/candidate_export.py")
    paths = [BACKEND / name for name in names] + list((BACKEND / "migrations").rglob("*.py"))
    return digest(encode({str(p.relative_to(BACKEND)): digest(p.read_bytes()) for p in paths}))


@contextmanager
def isolated_database(schema: str):
    engine = database_engine(test=True)
    try:
        # The schema name is generated here, never supplied on the command line.
        require(schema.startswith("evaluation_") and schema.isidentifier(), "unsafe schema")
        with engine.begin() as conn:
            version = conn.dialect.server_version_info
            require(conn.scalar(text("SELECT current_database()")) == "logiflow_test"
                    and version[0] == 16, "requires logiflow_test on PostgreSQL 16")
            conn.exec_driver_sql(f"CREATE SCHEMA {schema}")

        @event.listens_for(engine, "begin")
        def set_path(conn):
            conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")

        with engine.begin() as conn:
            cfg = Config(str(BACKEND / "alembic.ini"))
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")
        yield engine, version
    finally:
        engine.dispose()  # Retain this run's dedicated schema for inspection.


def final_decisions(engine: Engine) -> list[dict]:
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT d.kind, e.source AS carrier, e.event_id, d.reference_position,
                   a.source AS supplier, a.advice_number, d.asn_line_number,
                   o.source AS issuer, o.order_number, d.target_line_number,
                   d.outcome, d.reason, d.rule_version
            FROM current_matching_decisions d
            LEFT JOIN transport_status_events e ON e.id=d.status_event_id
            LEFT JOIN despatch_advices a ON a.id=d.asn_id
            LEFT JOIN transport_orders o ON o.id=d.target_order_id
        """))
        decisions = []
        for r in rows:
            require(r.rule_version == RULE_VERSION, "unexpected rule version")
            status = r.kind == "STATUS"
            source = ([r.kind, r.carrier, r.event_id, r.reference_position] if status else
                      [r.kind, r.supplier, r.advice_number, r.asn_line_number])
            target = None
            if r.outcome == "matched":
                target = [r.issuer, r.order_number]
                if not status:
                    target.append(r.target_line_number)
            decisions.append(dict(source=source, target=target, outcome=r.outcome,
                                  reason=r.reason, rule_version=r.rule_version))
    return sorted(decisions, key=lambda d: d["source"])


def process(engine: Engine, arrivals: list[dict], files: dict[str, bytes]) -> tuple[dict, dict]:
    receipts, samples = [], []
    start = perf_counter_ns()
    for entry in arrivals:
        kind = ROUTES[entry["route"]]
        raw = files[entry["path"]]
        before = perf_counter_ns()
        receipt = SERVICES[kind](engine, raw)
        samples.append(perf_counter_ns() - before)
        require(receipt.status in {"created", "duplicate", "parse_error", "validation_error", "conflict"},
                "unexpected submission failure")
        receipts.append((entry["instance"], kind, receipt))
    elapsed = perf_counter_ns() - start
    with engine.connect() as conn:
        issues = dict(conn.exec_driver_sql("SELECT id, issues FROM submissions").all())
    require(len(issues) == len(receipts), "incomplete submission ledger")
    submissions = [dict(instance=key, kind=kind, status=r.status, issues=issues[r.id])
                   for key, kind, r in receipts]
    predictions = dict(rule_version=RULE_VERSION, submissions=submissions,
                       decisions=final_decisions(engine))
    ordered = sorted(samples)
    n = len(samples)
    timing = dict(samples=n, latency_ns=samples, elapsed_ns=elapsed,
                  per_second=n * 1e9 / elapsed, p50_ms=ordered[ceil(n * .50)-1] / 1e6,
                  p95_ms=ordered[ceil(n * .95)-1] / 1e6)
    return predictions, timing


def run(dataset: str, *, candidates: bool = False) -> str:
    dataset = identifier(dataset)
    key = uuid4().hex
    schema = f"evaluation_{key}"
    directory = RESULTS / key
    directory.mkdir(parents=True, mode=0o700, exist_ok=False)
    print(f"run={key} schema={schema}", flush=True)
    stage(ROOT / "data/generated" / dataset, directory / "input")
    arrivals, files = inputs(directory / "input")
    hashes = checksums(files)
    fingerprint = source_identity(candidates)
    extra = {}
    with isolated_database(schema) as (engine, version):
        predictions, timing = process(engine, arrivals, files)
        if candidates:
            from .candidate_export import export, freeze

            ranked, candidate_timing = export(engine)
            require(final_decisions(engine) == predictions["decisions"], "exact decisions changed")
            missing, orphans = candidate_inventory(predictions["decisions"], ranked["evaluations"])
            require(not missing and not orphans, "candidate inventory differs from final unresolved decisions")
            extra = freeze(directory, ranked, candidate_timing)
    require(source_identity(candidates) == fingerprint, "runner sources changed during run")
    prediction_hash = write(directory / "predictions.json", predictions)
    timing_hash = write(directory / "timing.json", timing)
    # This completion marker is written last. Partial runs cannot be scored.
    write(directory / "frozen.json", dict(
        run_id=key, schema=schema, dataset=dataset, rule_version=RULE_VERSION,
        postgres=version, python=platform.python_version(), machine=platform.machine(),
        source_sha256=fingerprint, inputs=hashes, input_sha256=digest(encode(hashes)),
        predictions_sha256=prediction_hash, timing_sha256=timing_hash, **extra,
    ))
    print(f"predictions={prediction_hash} samples={timing['samples']}")
    return key


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", help="ID under data/generated")
    parser.add_argument("--candidates", action="store_true", help="freeze final advisory predictions too")
    args = parser.parse_args()
    run(args.dataset, candidates=args.candidates)
