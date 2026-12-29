"""Manual graphs and outcomes. No production matcher supplies expectations."""

import os

import pytest

from evaluation.artifacts import encode

from evaluation.metrics import Case, measure


FIRST = ("STATUS", "carrier", "E", 0)
SECOND = ("STATUS", "carrier", "E", 1)
ORDER = ("issuer", "001")
ASN = ("ASN", "supplier", "A", "01")
LINE = (*ORDER, "1")


def decision(source, target=None):
    return dict(source=list(source), target=list(target) if target else None,
                outcome="matched" if target else "unmatched",
                reason="exact_reference" if target else "missing_order_reference")


def test_perfect_and_delayed_multi_order():
    cases = [Case(FIRST, ORDER, "pending_then_explicit", "out_of_order"),
             Case(SECOND, ("issuer", "002"), "pending_then_explicit", "out_of_order")]
    predictions = [decision(c.source, c.target) for c in cases]
    perfect = measure(cases, predictions)
    assert perfect["clean"] == perfect["observable"] == dict(
        tp=2, fp=0, fn=0, precision=1, recall=1, f1=1)
    assert perfect["eligible_messages"] == 1 and perfect["coverage"] == 1
    partial = measure(cases, predictions[:1])
    assert partial["partial_messages"] == 1 and partial["clean"]["fn"] == 1
    assert partial["missing_decisions"] == 1


def test_wrong_duplicate_and_missing():
    cases = [Case(FIRST, ORDER, "explicit"), Case(ASN, LINE, "explicit")]
    wrong = decision(FIRST, ("issuer", "002"))
    result = measure(cases, [wrong, wrong, decision(ASN)])
    assert result["clean"] == dict(tp=0, fp=1, fn=2, precision=0, recall=0, f1=0)
    assert result["wrong_targets"] == result["duplicate_links"] == 1
    assert result["coverage"] == 0.5 and result["abstentions"] == 1


@pytest.mark.parametrize("category", ["ambiguous", "unknown_scope", "incompatible_order", "unmatched"])
def test_unsupported_automatic_link(category):
    cases = [Case(ASN, None if category == "unmatched" else LINE, category)]
    result = measure(cases, [decision(ASN, LINE)])
    assert result["unsupported_links"] == result["observable"]["fp"] == 1
    assert result["clean"]["tp"] == int(category != "unmatched")
    assert result["observable"]["recall"] is None
    assert result["eligible_messages"] == 1


def test_undefined_and_excluded():
    negative = measure([Case(ASN, None, "unmatched")], [decision(ASN)])
    assert negative["coverage"] == 0 and negative["abstentions"] == 1
    assert negative["clean"] == dict(tp=0, fp=0, fn=0, precision=None, recall=None, f1=None)
    invalid = measure([Case(ASN, LINE, "invalid_quantity")], [])
    assert invalid["coverage"] is None and invalid["clean"]["fn"] == 1
    assert invalid["observable"]["fn"] == 0


def manual_run(tmp_path, *, decisions=None):
    """One explicit line, one invalid line and one replay of the original T1."""
    from evaluation.artifacts import checksums, digest, encode, stage, write

    run = tmp_path / ("a" * 32)
    run.mkdir()
    root = tmp_path / "data"
    dataset = "manual"
    for area in ("generated", "private", "ground_truth"):
        (root / area / dataset).mkdir(parents=True)
    source = root / "generated" / dataset
    (source / "messages").mkdir()
    arrivals, receipts, instances = [], [], {}
    for i, (kind, canonical, category, outcome) in enumerate([
        ("T1", "001", "valid", "created"), ("ASN", "A", "explicit", "created"),
        ("ASN", "B", "invalid_quantity", "validation_error"), ("T1", "001", "duplicate", "duplicate"),
        ("STATUS", "E", "explicit", "created"),
    ], 1):
        key = str(i) * 32
        path = f"messages/{key}.json"
        arrivals.append(dict(arrival=i, instance=key, path=path, route="/api/v1/submissions/"+kind.lower()))
        (source / path).write_bytes(encode({"message_id": canonical}))
        receipts.append(dict(instance=key, kind=kind, status=outcome, issues=[]))
        instances[key] = dict(canonical=canonical, message_id=canonical, observable=category,
                              replay_of="1"*32 if i == 4 else None)
    (source / "arrival.json").write_bytes(encode(arrivals))
    stage(source, run / "input")
    hashes = checksums({str(p.relative_to(source)): p.read_bytes() for p in source.rglob("*.json")})
    labels = dict(instances=instances, events={"E": dict(carrier="carrier", issuer="issuer", orders=["001"])},
                  advice_lines={name: dict(supplier="supplier", line="01", issuer="issuer",
                                           order="001", order_line="1") for name in ("A", "B")})
    label_path = root / "ground_truth" / dataset / "labels.json"
    label_path.write_bytes(encode(labels))
    config = dict(count=5, split="development", profile="tiny", faults=dict(duplicate=1, invalid_quantity=1))
    manifest = dict(config=config, config_sha256=digest(encode(config)),
                    counts=dict(total=5, clean=4, T1=2, STATUS=1, ASN=2),
                    fault_ledger=[dict(instance="3"*32, fault="invalid_quantity", expected="invalid_quantity"),
                                  dict(instance="4"*32, fault="duplicate", expected="duplicate")],
                    sha256={"generated/"+k: v for k, v in hashes.items()} |
                           {"ground_truth/labels.json": digest(encode(labels))})
    (root / "private" / dataset / "manifest.json").write_bytes(encode(manifest))
    if decisions is None:
        decisions = [decision(ASN, LINE), decision(FIRST, ORDER)]
    predictions = dict(rule_version="exact.v1", submissions=receipts,
                       decisions=[d | {"rule_version": "exact.v1"} for d in decisions])
    pred_hash = write(run / "predictions.json", predictions)
    timing_hash = write(run / "timing.json", dict(samples=5, latency_ns=[1]*5, elapsed_ns=10,
                                                   per_second=5e8, p50_ms=1e-6, p95_ms=1e-6))
    write(run / "frozen.json", dict(dataset=dataset, run_id=run.name, schema="evaluation_"+run.name,
          postgres=[16], rule_version="exact.v1", source_sha256="b"*64, inputs=hashes,
          input_sha256=digest(encode(hashes)), predictions_sha256=pred_hash, timing_sha256=timing_hash))
    return run, root


def test_independent_inventory_and_denominators(tmp_path):
    from evaluation.scorer import frozen_run, report, verified_truth

    run, root = manual_run(tmp_path)
    meta, arrivals, predictions, _ = frozen_run(run)
    manifest, labels = verified_truth(root, meta)
    result = report(labels, manifest, arrivals, predictions)
    assert result["excluded_invalid"] == result["excluded_replays"] == 1
    assert result["overall"]["eligible_messages"] == 2
    assert result["overall"]["clean"]["fn"] == 1
    assert result["overall"]["observable"]["fn"] == 0
    assert result["by_fault"]["duplicate"]["submissions"] == {"duplicate": 1}
    predictions["decisions"].pop()
    missing = report(labels, manifest, arrivals, predictions)
    assert missing["overall"]["missing_decisions"] == 1
    assert missing["overall"]["clean"]["fn"] == 2
    assert missing["overall"]["observable"]["fn"] == 1
    assert missing["by_type"]["STATUS"]["abstentions"] == 1
    assert missing["by_fault"]["none"]["metrics"]["missing_decisions"] == 1
    # A processing rejection cannot shrink the independently declared denominator.
    predictions["submissions"][-1]["status"] = "conflict"
    assert report(labels, manifest, arrivals, predictions)["overall"]["coverage"] == .5


def score_manual(tmp_path, monkeypatch, decisions):
    from evaluation import scorer

    run, _ = manual_run(tmp_path, decisions=decisions)
    monkeypatch.setattr(scorer, "RESULTS", tmp_path)
    monkeypatch.setattr(scorer, "ROOT", tmp_path)
    return scorer.score(run.name)


def test_empty_frozen_decisions_are_misses(tmp_path, monkeypatch):
    result = score_manual(tmp_path, monkeypatch, [])
    overall = result["overall"]
    assert overall["missing_decisions"] == overall["abstentions"] == 2
    assert overall["clean"]["fn"] == 3 and overall["observable"]["fn"] == 2
    assert overall["coverage"] == 0 and overall["clean"]["precision"] is None


@pytest.mark.parametrize("extra, target", [(SECOND, ORDER), (("ASN", "other", "A", "01"), LINE)])
def test_unexpected_links_survive_report_grouping(tmp_path, monkeypatch, extra, target):
    # Replace the expected STATUS decision with two copies of an extraneous prediction.
    unexpected = decision(extra, target)
    result = score_manual(tmp_path, monkeypatch, [decision(ASN, LINE), unexpected, unexpected])
    overall = result["overall"]
    assert overall["clean"]["tp"] == overall["clean"]["fp"] == 1
    assert overall["clean"]["fn"] == 2
    assert overall["observable"] == dict(tp=1, fp=1, fn=1, precision=.5, recall=.5, f1=.5)
    assert overall["unsupported_links"] == overall["duplicate_links"] == 1
    assert overall["missing_decisions"] == 1 and overall["coverage"] == .5
    assert result["by_type"][extra[0]]["clean"]["fp"] == 1
    assert result["by_fault"]["unexpected"]["metrics"]["clean"]["fp"] == 1
    assert result["by_observation"]["unexpected"]["eligible_messages"] == 0


def test_invalid_source_link_keeps_its_label(tmp_path, monkeypatch):
    invalid = ("ASN", "supplier", "B", "01")
    result = score_manual(tmp_path, monkeypatch, [decision(invalid, LINE)])
    group = result["by_fault"]["invalid_quantity"]["metrics"]
    assert group["clean"]["tp"] == 1 and group["observable"]["fp"] == 1
    assert group["unsupported_links"] == 1 and group["eligible_messages"] == 0
    assert result["overall"]["coverage"] == 0


def test_malformed_frozen_target_still_rejected(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="invalid target"):
        score_manual(tmp_path, monkeypatch, [decision(ASN, ORDER)])


@pytest.mark.parametrize("file", ["input", "labels", "predictions", "timing"])
def test_checksum_mismatch(tmp_path, file):
    from evaluation.scorer import frozen_run, verified_truth

    run, root = manual_run(tmp_path)
    path = {"input": root / "generated/manual/arrival.json", "labels": root / "ground_truth/manual/labels.json",
            "predictions": run / "predictions.json", "timing": run / "timing.json"}[file]
    path.chmod(0o600)
    path.write_bytes(path.read_bytes() + b" ")
    path.chmod(0o400)
    with pytest.raises(ValueError, match="checksum"):
        meta, *_ = frozen_run(run)
        verified_truth(root, meta)


def test_freeze_precedes_labels(tmp_path, monkeypatch):
    from evaluation import scorer

    run, _ = manual_run(tmp_path)
    monkeypatch.setattr(scorer, "RESULTS", tmp_path)
    monkeypatch.setattr(scorer, "verified_truth", lambda *_: pytest.fail("opened truth before freeze"))
    (run / "frozen.json").unlink()
    with pytest.raises(ValueError, match="regular file"):
        scorer.score(run.name)


def test_input_only_stage_and_paths(tmp_path):
    from evaluation.artifacts import inputs, stage

    run, root = manual_run(tmp_path)
    staged = run / "input"
    assert {p.name for p in staged.iterdir()} == {"arrival.json", "messages"}
    assert all(not p.stat().st_mode & 0o222 for p in staged.rglob("*"))
    with pytest.raises(FileExistsError):
        stage(root / "generated/manual", staged)
    source = root / "generated/manual"
    target = next((source / "messages").iterdir())
    target.unlink()
    target.symlink_to(root / "ground_truth/manual/labels.json")
    with pytest.raises(ValueError, match="regular file"):
        inputs(source)


def test_cli_import_boundaries():
    import subprocess
    import sys
    from pathlib import Path

    for command, forbidden in [("runner", ("synthetic", "evaluation.scorer", "evaluation.metrics")),
                               ("scorer", ("synthetic", "matching", "matching_store", "persistence",
                                           "evaluation.runner", "database"))]:
        script = f"import sys, evaluation.{command}; assert set({forbidden!r}).isdisjoint(sys.modules)"
        subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[1], check=True)


@pytest.mark.skipif(not os.getenv("TEST_DB_PASSWORD"), reason="PostgreSQL required")
def test_runner_final_order_and_late_resolution(db):

    from evaluation.runner import process

    rows = [
        ("status", dict(type="STATUS", source="C", event_id="E", message_id="S", trip_reference="TR",
                        event_type="PICKUP", event_time="2026-03-01T10:00:00Z",
                        order_references=[dict(order_source="T", order_number="O")])),
        ("asn", dict(type="ASN", source="D", message_id="M", advice_number="A",
                     supplier_code="S", plant_code="P", dispatch_date="2026-03-01",
                     lines=[dict(line_number="01", part_number="A", unit="PCE", quantity="3",
                                 order_reference=dict(order_source="T", order_number="O", line_number="1"))])),
        ("t1", dict(type="T1", source="T", message_id="M", order_number="O", supplier_code="S",
                    plant_code="P", dispatch_date="2026-03-01", lines=[dict(line_number="1", part_number="A")])),
    ]
    arrivals = [dict(route="/api/v1/submissions/"+kind, path=kind, instance=kind) for kind, _ in rows]
    predictions, timing = process(db, arrivals, {kind: encode(doc) for kind, doc in rows})
    assert timing["samples"] == 3
    assert [d["source"] for d in predictions["decisions"]] == [["ASN", "D", "A", "01"], ["STATUS", "C", "E", 0]]
    assert [d["target"] for d in predictions["decisions"]] == [["T", "O", "1"], ["T", "O"]]
    assert all(d["outcome"] == "matched" for d in predictions["decisions"])


def test_runner_reads_only_staged_inputs_and_code(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from pathlib import Path

    from evaluation import runner

    _, data = manual_run(tmp_path)
    output = tmp_path / "results"
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(runner, "RESULTS", output)
    original = Path.open

    def guarded(path, *args, **kwargs):
        if path.is_relative_to(data) and not path.is_relative_to(data / "generated/manual"):
            pytest.fail(f"unexpected dataset read {path}")
        return original(path, *args, **kwargs)

    @contextmanager
    def no_database(schema):
        yield None, (16, 0)

    monkeypatch.setattr(Path, "open", guarded)
    monkeypatch.setattr(runner, "isolated_database", no_database)

    def fail_service(*args):
        raise RuntimeError("infrastructure unavailable")

    monkeypatch.setitem(runner.SERVICES, "T1", fail_service)
    with pytest.raises(RuntimeError, match="infrastructure unavailable"):
        runner.run("manual")
    directory, = output.iterdir()
    assert (directory / "input/arrival.json").is_file()
    assert not (directory / "frozen.json").exists()


def test_refuse_non_development_manifest(tmp_path):
    from evaluation.artifacts import digest, read_json
    from evaluation.scorer import frozen_run, verified_truth

    run, root = manual_run(tmp_path)
    meta, *_ = frozen_run(run)
    path = root / "private/manual/manifest.json"
    manifest = read_json(path.read_bytes())
    manifest["config"]["split"] = "unapproved"
    manifest["config_sha256"] = digest(encode(manifest["config"]))
    path.write_bytes(encode(manifest))
    with pytest.raises(ValueError, match="development"):
        verified_truth(root, meta)
