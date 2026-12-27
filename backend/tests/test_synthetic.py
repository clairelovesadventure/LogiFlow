import json
import re
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest

from asn import process_asn
from status import process_status
from synthetic.config import encode, load
from synthetic.export import build, export
from synthetic.rendering import render
from synthetic.scenarios import construct, truth
from t1 import process_t1

CONFIGS = Path(__file__).resolve().parents[2] / "data/configs"
TINY = load(CONFIGS / "tiny-development.json")
VALIDATORS = {"T1": process_t1, "STATUS": process_status, "ASN": process_asn}


@pytest.fixture(params=["tiny-development", "tiny-held-out", "demo-development", "demo-held-out"])
def config(request):
    return load(CONFIGS / f"{request.param}.json")


def test_repeatable_exports(config, tmp_path):
    for name in ("first", "second"):
        export(config, tmp_path, name)
    files = build(config)
    assert len(list(tmp_path.glob("generated/first/messages/*"))) == config["count"]
    for path, raw in files.items():
        area, relative = path.split("/", 1)
        for name in ("first", "second"):
            assert (tmp_path / area / name / relative).read_bytes() == raw
    private = files.pop("private/manifest.json")
    metadata = json.loads(private)
    assert metadata["sha256"] == {p: sha256(b).hexdigest() for p, b in files.items()}
    assert metadata["config_sha256"] == sha256(encode(config)).hexdigest()
    if config == TINY:
        assert sha256(private).hexdigest() == "fd9db702216801ca255e09a67f782d4a125c4964a12d2b5560d27216949f374a"


def test_graph_and_contracts(config):
    trips = construct(config)
    clean = render(config, trips)
    labels = truth(trips)
    assert len(clean) == 7 * config["trips"]
    for msg in clean.values():
        assert VALIDATORS[msg["type"]](encode(msg)).status == "valid"
    for trip in trips:
        event = labels["events"][trip.event]
        assert event["trip"] == trip.reference
        assert event["orders"] == [r["order_number"] for r in clean[trip.event]["order_references"]]
        first, second, ambiguous, negative = trip.advices
        assert first.number != second.number and first.target == second.target
        assert ambiguous.target in trip.orders and negative.target is None
        for advice in trip.advices:
            label = labels["advice_lines"][advice.number]
            line = clean[advice.number]["lines"][0]
            assert Decimal(line["quantity"]) == advice.quantity > 0
            assert label["order"] == advice.target
            if advice.scoped:
                ref = line["order_reference"]
                assert ref["order_source"] == clean[advice.target]["source"]
                assert ref["order_number"] == advice.target
                assert ref["line_number"] == label["order_line"]
            else:
                assert "order_reference" not in line
            if advice.target:
                for order in trip.orders:
                    assert clean[order]["supplier_code"] == advice.supplier
                    assert clean[order]["lines"][-1]["part_number"] == line["part_number"]
            else:
                assert label["trip"] is None and advice.supplier != trip.supplier
    for total in labels["despatched_totals"]:
        expected = sum(Decimal(line["quantity"]) for line in labels["advice_lines"].values()
                       if line["order"] == total["order"] and line["unit"] == total["unit"])
        assert Decimal(total["quantity"]) == expected


def test_observable_faults(config):
    files = build(config)
    arrival = json.loads(files["generated/arrival.json"])
    labels = json.loads(files["ground_truth/labels.json"])
    ledger = json.loads(files["private/manifest.json"])["fault_ledger"]
    assert Counter(entry["fault"] for entry in ledger) == config["faults"]
    faults = {entry["instance"]: entry for entry in ledger}
    assert len(faults) == len(ledger)
    assert len(arrival) == (30 if config["profile"] == "tiny" else 300)
    assert {p for p in files if p.startswith("generated/")} == {
        "generated/arrival.json", *("generated/" + row["path"] for row in arrival)
    }
    seen, orders = {}, {}
    for position, row in enumerate(arrival, 1):
        key = row["instance"]
        assert re.fullmatch("[a-f0-9]{32}", key)
        assert row["arrival"] == position and row["path"] == f"messages/{key}.json"
        assert set(row) == {"arrival", "route", "instance", "path"}
        raw = files["generated/" + row["path"]]
        info = labels["instances"][key]
        fault = faults.get(key)
        expected = info["observable"]
        if fault:
            assert fault["expected"] == expected
        if expected == "duplicate":
            assert raw == seen[info["replay_of"]]
        else:
            assert raw not in seen.values()
        seen[key] = raw
        kind = row["route"].split("/")[-1].upper()
        assert row["route"] == f"/api/v1/submissions/{kind.lower()}"
        result = VALIDATORS[kind](raw)
        if expected in {"invalid_json", "invalid_quantity", "invalid_event_time", "required"}:
            assert result.issues[0].code == expected
            assert list(result.issues[0].location) == fault["location"]
            continue
        assert result.status == "valid"
        msg = json.loads(raw)
        assert msg["type"] == kind and msg["message_id"] == info["message_id"]
        if kind == "T1":
            orders[msg["order_number"]] = msg
        elif kind == "STATUS":
            present = [r["order_number"] in orders for r in msg["order_references"]]
            assert present == [True, expected != "pending_then_explicit"]
        elif expected == "unknown_scope":
            assert "order_source" not in msg["lines"][0]["order_reference"]
        elif expected == "incompatible_order":
            ref = msg["lines"][0]["order_reference"]
            target = orders[ref["order_number"]]
            assert target["source"] == ref["order_source"]
            assert target["plant_code"] != msg["plant_code"]
            assert labels["advice_lines"][info["canonical"]]["order"] != ref["order_number"]


def test_splits_and_seed():
    populations = {}
    seeds = set()
    for path in CONFIGS.glob("*.json"):
        c = load(path)
        assert c["seed"] not in seeds
        seeds.add(c["seed"])
        trips = construct(c)
        assert trips != construct(c | {"seed": c["seed"] + 1})
        values = populations.setdefault(c["split"], set())
        for t in trips:
            values.update([t.reference, t.carrier, t.event, t.issuer, *t.orders, t.supplier,
                           t.plant, *t.parts, (len(t.parts), t.unit)])
            for a in t.advices:
                values.update([a.number, a.supplier])
    assert populations["development"].isdisjoint(populations["held-out"])


@pytest.mark.parametrize("changes", [
    {"count": 300}, {"seed": True}, {"clock": "today"}, {"revision": 0},
    {"schemas": {}}, {"split": "held-out"}, {"profile": "stress"}, {"trips": 3},
    {"faults": {}}, {"faults": TINY["faults"] | {"duplicate": -1}},
    {"faults": TINY["faults"] | {"out_of_order": 4}},
    {"faults": TINY["faults"] | {"malformed": 3}},
])
def test_invalid_config(changes):
    with pytest.raises(ValueError):
        build(TINY | changes)


def test_destination(tmp_path):
    for name in ("../escape", "/absolute", "", ".", "a/b"):
        with pytest.raises(ValueError):
            export(TINY, tmp_path, name)
    (tmp_path / "private").symlink_to(tmp_path)
    with pytest.raises(FileExistsError):
        export(TINY, tmp_path, "blocked")
    assert not (tmp_path / "generated").exists()
    root = tmp_path / "data"
    root.mkdir()
    export(TINY, root, "existing")
    path = root / "generated/existing/arrival.json"
    before = path.read_bytes()
    with pytest.raises(FileExistsError):
        export(TINY, root, "existing")
    assert path.read_bytes() == before
