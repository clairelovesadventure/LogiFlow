# Synthetic data specification

[ADR-013](adr/013-synthetic-data-and-ground-truth.md) requires independent truth before corruption. The [generator](../backend/synthetic/) implements single-message JSON for the [T1, STATUS and ASN contracts](DATA_MODEL.md). All entities are fictional. All distributions are synthetic experimental choices and do not represent measured VW distributions. Use no proprietary records or confidential mappings.

## Reproduction

Run from the repository root with Python 3.12. Choose new destination IDs on each run.

```sh
cd backend
uv run --locked python -m synthetic ../data/configs/tiny-development.json run01
uv run --locked python -m synthetic ../data/configs/tiny-held-out.json run02
uv run --locked python -m synthetic ../data/configs/demo-development.json run03
uv run --locked python -m synthetic ../data/configs/demo-held-out.json run04
```

Each [configuration](../data/configs/) pins a schema version and revision, generator and random algorithm versions, message schemas, seed, split, family, trip count, faults, final count and UTC clock. Version 1 accepts Tiny and Demo only. Standard and Stress remain deferred. Hand-authored fixtures remain separate.

| Profile per split | Trips | Clean messages | T1 replays | Final | Development seed | Held-out seed |
|---|---:|---:|---:|---:|---:|---:|
| Tiny | 4 | 28 | 2 | 30 | 7111 | 8111 |
| Demo | 40 | 280 | 20 | 300 | 7381 | 8381 |

SHA-256 of the serialized split, seed and stream name seeds separate Python 3.12 MT19937 streams for entities, events, messages, instances, faults and arrival. Each opaque identifier uses 128 random bits. The destination ID stays outside serialized data. JSON uses sorted keys, compact separators, ASCII escapes and one LF, encoded as UTF-8. Configuration digests cover this canonical representation. Reproduce with the same code, configuration and Python 3.12 runtime.

## Clean graph and labels

Each group contains two T1 orders sharing issuer, supplier, plant, dispatch day and materials. A carrier PICKUP event cites both orders on one trip. Event time is a whole-second offset in the 30 days starting at the fixed clock. Dispatch dates use the UTC event day. The supplier issues its own advice.

Two distinct advices split a shipment against one randomly chosen order line. A third has a hidden target among the two orders and omits the reference. Both orders support the same visible evidence. A fourth comes from an unrelated supplier with no true order or trip. Development orders have one material and whole PCE quantities from 1 to 9000. Held-out orders have two materials and advice for the second in 0.001–9.000 KG. The families use separate populations. Keep every replay and any future revision or encoding within its split.

Before rendering, the graph supplies event-to-order edges, intended trips, advice-line targets, explicit negatives and exact Decimal totals by target line, part and unit. Totals describe clean despatches, including hidden targets, excluding unrelated lines and replays. They are independent of observed validity. The evaluator maps each instance to its canonical business key, envelope message ID, observable outcome and optional replay origin. Keys are unique within generated graphs. Production code supplies no labels.

## Faults and arrival

Reserve replay slots first. Require at least two groups and exactly seven clean messages per group plus the configured copies. Select distinct targets within each pool. Preserve one complete explicit split shipment, preferably in a delayed group. Each non-replay fault occurs once in Tiny and ten times in Demo.

| Fault | Change and observable expectation |
|---|---|
| duplicate | Copy an original T1 byte for byte after its first appearance. One business effect |
| missing_field | Remove ASN plant_code. Expect required |
| invalid_quantity | Set a line quantity to zero. Expect invalid_quantity |
| invalid_timestamp | Replace event_time with invalid text. Expect invalid_event_time |
| unknown_issuer | Omit order_source. Scope is unknown and no automatic link is justified |
| contradiction | Cite an existing scoped line whose supplier, plant and part disagree. Expect incompatible evidence |
| malformed | Truncate serialized ASN bytes. Expect invalid_json |
| out_of_order | Deliver STATUS between its two orders. The second reference starts pending |

The five ASN faults draw from scoped advices outside the protected group. Timestamp and arrival faults use separate events. Replay selects each source order at most once. Seeded selection among ready instances respects these constraints. Otherwise orders precede their event and advices. Unknown scope, ambiguity, contradictory evidence and a legitimate negative have distinct meanings. Relationship outcomes are expectations for future matching.

## Output and isolation

- `data/generated/<id>/arrival.json` lists one-based arrival, opaque instance, relative path and ingestion route. Each messages/ file holds exactly one raw body. Use the manifest even for malformed bytes.
- `data/private/<id>/manifest.json` records configuration, digest, counts, checksums for every input and label file, and the fault ledger with instance, zero-based field path and expected outcome.
- `data/ground_truth/<id>/labels.json` holds clean relationships, quantities and instance annotations.

The CLI refuses existing targets and symlinked output areas. A failed write can leave incomplete directories. Inspect them and retry under a new ID. Ignore rules exclude all three areas from Git. Give processing only a read-only copy of the input subtree. Keep configs and labels outside its access. Freeze predictions before exposing labels to the evaluator. See the [test strategy](TEST_STRATEGY.md) for split checks and future evaluation.
