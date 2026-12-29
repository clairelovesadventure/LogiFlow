"""Independent business-key predictions and clean graph expectations."""

import os
from pathlib import Path
import subprocess
import sys
from contextlib import contextmanager

import pytest

from evaluation.artifacts import encode, read_json
from evaluation.candidate_metrics import measure, validate
from evaluation.metrics import Case
from test_evaluation import manual_run

PG = pytest.mark.skipif(not os.getenv("TEST_DB_PASSWORD"), reason="PostgreSQL required")
TRUE = ("T", "O", "1")


def source(name):
    return ("ASN", "D", name, "L")


def row(name, *items, outcome="ranked", reason="unique_top_score", ties=1):
    return dict(source=list(source(name)), outcome=outcome, reason=reason,
                pool_size=101 if outcome == "overflow" else len(items),
                pool_size_is_lower_bound=outcome == "overflow", top_tie_count=ties,
                candidates=[dict(target=["T", order, "1"], score=score, semantic_rank=rank)
                            for order, score, rank in items])


def document(*rows):
    return dict(schema_version="candidate-predictions.v1", policy_version="rank.v1",
                exact_rule_version="exact.v1", evaluations=list(rows))


def test_fixed_populations_and_anomalies():
    cases = [Case(source("A"), TRUE, "ambiguous"), Case(source("B"), TRUE, "unknown_scope"),
             Case(source("C"), TRUE, "incompatible_order"), Case(source("D"), None, "unmatched"),
             Case(source("E"), TRUE, "invalid_quantity"), Case(source("F"), TRUE, "ambiguous")]
    rows = [row("A", ("O", 50, 1)), row("C", outcome="blocked", reason="exact_conflict", ties=0),
            row("D", ("O", 50, 1)), row("F", ("wrong", 50, 1)), row("X", ("O", 50, 1))]
    result = measure(cases, validate(document(*rows)))
    assert result["primary"]["denominator"] == 3
    assert result["broader"]["denominator"] == 4
    for k in ("1", "3", "5"):
        assert result["primary"]["recall_at"][k]["guaranteed"] == 1/3
        assert result["broader"]["recall_at"][k]["optimistic"] == .25
    assert result["missing"] == [list(source("B"))]
    assert result["unexpected"] == [list(source("X"))]
    assert result["negative_proposals"] == result["wrong_targets"] == 1
    assert result["unsupported_recommendations"] == 2
    assert result["outcomes"]["blocked"] == 1


@pytest.mark.parametrize("k", [1, 3, 5])
def test_crossing_boundary_independent_of_display(k):
    higher = [(str(i), 60-i, i+1) for i in range(k-1)]
    tied = [("O", 50, k), ("Z", 50, k)]
    for pair in (tied, tied[::-1]):
        item = row("A", *higher, *pair)
        if k == 1:
            item.update(outcome="ambiguous", reason="equal_top_scores", top_tie_count=2)
        result = measure([Case(source("A"), TRUE, "ambiguous")], validate(document(item)))
        assert result["primary"]["recall_at"][str(k)] == dict(
            optimistic_hits=1, guaranteed_hits=0, optimistic=1, guaranteed=0)
        assert result["primary"]["retrieved"] == 1


def test_empty_overflow_and_undefined():
    rows = [row("A", outcome="overflow", reason="candidate_pool_overflow", ties=0),
            row("B", outcome="no_candidates", reason="no_compatible_targets", ties=0)]
    result = measure([Case(source(n), TRUE, "ambiguous") for n in "AB"], validate(document(*rows)))
    assert result["abstentions"] == 2 and result["outcomes"]["overflow"] == 1
    assert result["primary"]["recall_at"]["5"]["optimistic"] == 0
    assert measure([], [])["primary"]["recall_at"]["1"]["guaranteed"] is None


@pytest.mark.parametrize("defect", ["source", "duplicate", "rank", "score", "policy", "count",
                                    "outcome", "target", "ties", "overflow"])
def test_malformed_predictions(defect):
    item = row("A", ("O", 50, 1), ("Z", 40, 2))
    data = document(item)
    first, second = item["candidates"]
    if defect == "source":
        data["evaluations"].append(item)
    elif defect == "duplicate":
        second["target"] = first["target"]
    elif defect == "rank":
        second["semantic_rank"] = 1
    elif defect == "score":
        first["score"] = True
    elif defect == "policy":
        data["policy_version"] = "other"
    elif defect == "count":
        item["pool_size"] = 99
    elif defect == "outcome":
        item["outcome"] = "blocked"
    elif defect == "target":
        first["target"].pop()
    elif defect == "ties":
        item["top_tie_count"] = 2
    else:
        item["pool_size_is_lower_bound"] = True
    with pytest.raises(ValueError):
        validate(data)


def test_import_isolation():
    for module, forbidden in [
        ("candidate_scorer", ["ranking", "ranking_store", "database", "sqlalchemy", "matching"]),
        ("candidate_export", ["evaluation.candidate_scorer", "evaluation.scorer", "synthetic"]),
    ]:
        code = f"import sys, evaluation.{module}; assert set({forbidden!r}).isdisjoint(sys.modules)"
        subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1], check=True)


def test_manual_freeze_and_checksums(tmp_path, monkeypatch):
    from evaluation import candidate_scorer, scorer
    from evaluation.candidate_export import freeze
    from evaluation.artifacts import write

    run, root = manual_run(tmp_path)
    marker = run / "frozen.json"
    meta = read_json(marker.read_bytes())
    marker.unlink()
    meta.update(freeze(run, document(), dict(samples=0, elapsed_ns=100, latency_ns=[])))
    write(marker, meta)
    for module in (candidate_scorer, scorer):
        monkeypatch.setattr(module, "ROOT", root.parent)
        monkeypatch.setattr(module, "RESULTS", tmp_path)
    result = candidate_scorer.score(run.name)
    assert result["excluded_invalid"] == result["excluded_replays"] == 1
    assert result["overall"]["primary"]["denominator"] == 0
    assert scorer.score(run.name)["overall"]["observable"]["tp"] == 2
    monkeypatch.setattr(candidate_scorer, "verified_truth", lambda *_: pytest.fail("opened truth"))
    for name in ("candidate_predictions", "candidate_timing"):
        path = run / f"{name}.json"
        raw = path.read_bytes()
        for value in (b"{}", raw):
            path.chmod(0o600)
            path.write_bytes(value)
            path.chmod(0o400)
            if value != raw:
                with pytest.raises(ValueError, match="checksum"):
                    candidate_scorer.score(run.name)


@PG
def test_export_stale_and_trusted_outputs(db):
    from fastapi.testclient import TestClient
    from api import create_app
    from evaluation.candidate_export import export
    from evaluation.runner import final_decisions
    from test_ranking_postgres import order, status, advice, scalar

    status(db, "T")
    order(db)
    advice(db, dict(order_source="T", order_number="O", line_number="1"))
    advice(db, name="X")
    with TestClient(create_app(db)) as client:
        base = "/api/v1/transport-orders/1/"
        assert client.post(base + "publication").is_success

        def snapshot():
            responses = [client.get(path) for path in [
                base + "published-facts", base + "reconciliation",
                "/api/v1/transport-trips/1/digital-transport-file"]]
            assert all(r.is_success for r in responses)
            return [r.json() for r in responses], scalar(db, "SELECT jsonb_agg(d ORDER BY id) FROM matching_decisions d")

        before = snapshot()
        first, timing = export(db)
        assert timing["samples"] == 1
        assert first == document(row("X", ("O", 50, 1)))
        assert snapshot() == before
        exact = final_decisions(db)
        order(db, "B")
        second, _ = export(db)
        assert second == document(row("X", ("B", 50, 1), ("O", 50, 1),
                                     outcome="ambiguous", reason="equal_top_scores", ties=2))
        assert final_decisions(db) == exact
        assert encode(export(db)[0]) == encode(second)


@PG
@pytest.mark.parametrize("start", [1, 900])
def test_input_only_runner_stable_across_identities(db, tmp_path, monkeypatch, start):
    from evaluation import runner
    from evaluation.scorer import frozen_run

    _, data = manual_run(tmp_path)
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(runner, "RESULTS", tmp_path / "runs")
    original = Path.open

    def guarded(path, *args, **kwargs):
        if path.is_relative_to(data) and not path.is_relative_to(data / "generated/manual"):
            pytest.fail(f"unexpected dataset read {path}")
        return original(path, *args, **kwargs)

    @contextmanager
    def isolated(schema):
        yield db, (16, 0)

    with db.begin() as conn:
        for table in ("matching_decisions", "candidate_evaluations", "transport_orders", "despatch_advices"):
            conn.exec_driver_sql(f"ALTER TABLE {table} ALTER COLUMN id RESTART WITH {start}")
    monkeypatch.setattr(Path, "open", guarded)
    monkeypatch.setattr(runner, "isolated_database", isolated)
    files = sorted((data / "generated/manual/messages").iterdir())
    header = dict(supplier_code="S", plant_code="P", dispatch_date="2026-03-01")
    files[0].write_bytes(encode(dict(header, source="T", type="T1", message_id="O", order_number="O",
                                     lines=[dict(line_number="1", part_number="A")])))
    files[1].write_bytes(encode(dict(header, source="D", type="ASN", message_id="A", advice_number="A",
                                     lines=[dict(line_number="L", part_number="A", quantity="3", unit="PCE")])))
    key = runner.run("manual", candidates=True)
    directory = runner.RESULTS / key
    frozen_run(directory)
    assert (directory / "candidate_predictions.json").read_bytes() == encode(document(row("A", ("O", 50, 1))))


def test_offline_tied_positive_and_baseline_preservation(tmp_path, monkeypatch):
    from evaluation import candidate_scorer, scorer
    from evaluation.artifacts import digest, write
    from evaluation.candidate_export import freeze
    from test_evaluation import ASN, FIRST, ORDER, decision

    run, root = manual_run(tmp_path, decisions=[decision(ASN), decision(FIRST, ORDER)])
    label_path = root / "ground_truth/manual/labels.json"
    labels = read_json(label_path.read_bytes())
    labels["instances"]["2"*32]["observable"] = "ambiguous"
    label_path.write_bytes(encode(labels))
    manifest_path = root / "private/manual/manifest.json"
    manifest = read_json(manifest_path.read_bytes())
    manifest["sha256"]["ground_truth/labels.json"] = digest(label_path.read_bytes())
    manifest_path.write_bytes(encode(manifest))
    marker = run / "frozen.json"
    meta, arrivals, predictions, _ = scorer.frozen_run(run)
    before = scorer.report(labels, manifest, arrivals, predictions)
    marker.unlink()
    tie = row("A", ("001", 50, 1), ("002", 50, 1), ties=2, outcome="ambiguous", reason="equal_top_scores")
    tie["source"] = list(ASN)
    for candidate in tie["candidates"]:
        candidate["target"][0] = "issuer"
    meta.update(freeze(run, document(tie), dict(samples=1, elapsed_ns=100, latency_ns=[80])))
    write(marker, meta)
    monkeypatch.setattr(candidate_scorer, "ROOT", root.parent)
    monkeypatch.setattr(candidate_scorer, "RESULTS", tmp_path)
    result = candidate_scorer.score(run.name)
    assert result["overall"]["primary"]["denominator"] == result["overall"]["broader"]["denominator"] == 1
    assert result["by_type"]["ASN"]["primary"]["recall_at"]["1"]["guaranteed"] == 0
    assert result["by_fault"]["none"]["primary"]["recall_at"]["1"]["optimistic"] == 1
    assert result["by_observation"]["ambiguous"]["primary"]["recall_at"]["3"]["guaranteed"] == 1
    assert result["overall"]["ambiguity_rate"] == 1
    _, arrivals, predictions, _ = scorer.frozen_run(run)
    assert scorer.report(labels, manifest, arrivals, predictions) == before


def test_status_reference_positions_and_missing_prediction():
    event = ("STATUS", "C", "E")
    cases = [Case((*event, i), ("T", str(i)), "unknown_scope") for i in range(2)]
    item = row("A", ("0", 40, 1))
    item["source"] = [*event, 0]
    item["candidates"][0]["target"] = ["T", "0"]
    result = measure(cases, validate(document(item)))
    assert result["missing"] == [[*event, 1]]
    assert result["primary"]["denominator"] == 2
    assert result["primary"]["recall_at"]["1"]["guaranteed"] == .5


@pytest.mark.parametrize("scenario", ["matched", "orphan", "missing", "valid"])
def test_cross_artifact_inventory(tmp_path, monkeypatch, scenario):
    """Same labelled positive and correct target, varying only the two final inventories."""
    from evaluation import candidate_scorer
    from evaluation.artifacts import digest, write
    from test_evaluation import ASN, FIRST, LINE, ORDER, decision

    decisions = [decision(FIRST, ORDER)]
    if scenario != "orphan":
        decisions.append(decision(ASN, LINE if scenario == "matched" else None))
    run, root = manual_run(tmp_path, decisions=decisions)
    labels_path = root / "ground_truth/manual/labels.json"
    labels = read_json(labels_path.read_bytes())
    labels["instances"]["2"*32]["observable"] = "ambiguous"
    labels_path.write_bytes(encode(labels))
    manifest_path = root / "private/manual/manifest.json"
    manifest = read_json(manifest_path.read_bytes())
    manifest["sha256"]["ground_truth/labels.json"] = digest(labels_path.read_bytes())
    manifest_path.write_bytes(encode(manifest))

    item = row("A", ("001", 50, 1))
    item["source"] = list(ASN)
    item["candidates"][0]["target"] = list(LINE)
    rows = [] if scenario == "missing" else [item]
    marker = run / "frozen.json"
    meta = read_json(marker.read_bytes())
    marker.unlink()
    timing = dict(samples=len(rows), elapsed_ns=100, latency_ns=[80]*len(rows))
    write(marker, dict(meta, candidate_schema="candidate-predictions.v1", candidate_policy="rank.v1",
                       candidate_count=len(rows), candidate_timing_sha256=write(run / "candidate_timing.json", timing),
                       candidate_predictions_sha256=write(run / "candidate_predictions.json", document(*rows))))
    monkeypatch.setattr(candidate_scorer, "ROOT", root.parent)
    monkeypatch.setattr(candidate_scorer, "RESULTS", tmp_path)
    if scenario == "matched":
        monkeypatch.setattr(candidate_scorer, "verified_truth", lambda *_: pytest.fail("opened truth"))
        with pytest.raises(ValueError, match="matched exact"):
            candidate_scorer.score(run.name)
        assert not (run / "candidate_report.json").exists()
        return

    result = candidate_scorer.score(run.name)
    inventory = result["inventory"]
    assert inventory["missing_evaluations"] == ([list(ASN)] if scenario == "missing" else [])
    assert inventory["orphan_sources"] == ([list(ASN)] if scenario == "orphan" else [])
    assert inventory["orphan_recommendations"] == int(scenario == "orphan")
    for group in [result["overall"], result["by_fault"]["none"], result["by_type"]["ASN"],
                  result["by_observation"]["ambiguous"]]:
        assert group["outcomes"]["ranked"] == int(scenario != "missing")
        for population in ("primary", "broader"):
            metrics = group[population]
            assert metrics["denominator"] == 1
            assert metrics["retrieved"] == int(scenario == "valid")
            for cutoff in metrics["recall_at"].values():
                assert cutoff["optimistic"] == cutoff["guaranteed"] == int(scenario == "valid")


@pytest.mark.parametrize("sources", [[], ["X"], ["A", "A"]])
def test_runner_rejects_inventory_mismatch_before_freeze(tmp_path, monkeypatch, sources):
    from evaluation import candidate_export, runner
    from test_evaluation import decision

    manual_run(tmp_path)
    predictions = dict(decisions=[decision(source("A"))])

    @contextmanager
    def isolated(schema):
        yield None, (16, 0)

    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(runner, "RESULTS", tmp_path / "runs")
    monkeypatch.setattr(runner, "isolated_database", isolated)
    monkeypatch.setattr(runner, "process", lambda *_: (predictions, {}))
    monkeypatch.setattr(runner, "final_decisions", lambda _: predictions["decisions"])
    monkeypatch.setattr(candidate_export, "export", lambda _: (
        document(*(row(name, ("O", 50, 1)) for name in sources)), {}))
    with pytest.raises(ValueError, match="inventory"):
        runner.run("manual", candidates=True)
    directory, = runner.RESULTS.iterdir()
    assert not (directory / "frozen.json").exists()
    assert not (directory / "candidate_predictions.json").exists()
