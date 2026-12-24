# Synthetic data specification

Proposed implementation details under accepted [ADR-013](adr/013-synthetic-data-and-ground-truth.md). No datasets have been generated. Use fictional entities only. Exclude proprietary Volkswagen or Audi records, real correspondence and confidential mappings.

Before slice 1, track independent hand-authored inputs and test expectations separately under data/fixtures/. Track reproducible generator configurations under data/configs/. Extend generation incrementally as each message contract stabilizes. Use data/generated/ for generated inputs, data/private/ for private manifests, data/ground_truth/ for evaluator-only labels and benchmarks/results/ for local measurements. Ignore rules prevent accidental staging only. Enforce isolation separately.

## Reproducible generation

1. Pin generator, configuration schema, configuration revision, message schema and random algorithm versions. Supply a master seed, split, profile, scenario mix, fault rates or counts, fixed clock and output formats. Derive named deterministic streams for entities, events, faults and arrival order. Fix sorting, UTF-8 serialization and date formatting.
2. Create fictional suppliers, carriers, plants and materials. Build clean trips, orders, despatch lines and status timelines using [documented assumptions](DATA_MODEL.md). Include multi-order trips and repeated suppliers. P1 adds confirmations and synthetic emails with supported, missing and contradictory claims.
3. Save true typed edges, event identities, expected quantities and legitimate negatives from scenario construction before corrupting messages. Use opaque independent message handles. Never encode hidden parents in filenames, IDs or row order.
4. Render JSON objects or arrays and CSV with headers. For CSV repeat parent fields per line and group by scoped message ID. Reject inconsistent parent values. Keep a complete unit in one artifact. Apply configured faults to copies, recording affected locations and expected outcomes privately. Apply malformed-byte faults after serialization. Reserve duplicate slots before generation so final counts hold.
5. Produce a private manifest with configuration digest, versions, seed, split, counts, checksums and fault ledger. Verify clean graph invariants and recompute checksums on repeat generation. Reject impossible configurations explicitly.

| Profile | Final structured message instances | Purpose |
|---|---:|---|
| Tiny | 30 | Debugging |
| Demo | 300 | Local walkthrough |
| Standard | 5,000 | Matching regression |
| Stress | 60,000 | Resource measurement |

Counts include duplicates and malformed instances. Alternative encodings count once per logical profile. Emails are additional. Split large profiles across [bounded artifacts](REQUIREMENTS.md). Isolate malformed syntax cases when needed to preserve independent parsing. These are synthetic targets without claims about real distributions.

## Fault contract

| Injected change | Expected observable outcome |
|---|---|
| Missing required field | Located blocking issue |
| Inconsistent identifier | Resolve only a documented alias |
| Duplicate message | One event effect |
| Conflicting business references | Conflict, no automatic link |
| Invalid format | Field error |
| Date inconsistency | Temporal finding under the configured scenario rule |
| Malformed message | Parse error linked to raw bytes |
| Ambiguous match | Abstain and expose alternatives |
| Unmatched message | No invented relationship |
| Out-of-order arrival | Reconsider pending link when target arrives |

Record observable expectations separately from hidden truth. A true edge can become unknowable after corruption. Derive expectations from scenario design and fault intent, never by calling production matching or normalization rules.

## Isolation

Partition by scenario family and business entities before rendering. Use disjoint development and held-out seeds. Keep all encodings, revisions and duplicates of a scenario in its split. Give processing only a read-only input export, without seeds, private manifests, fault annotations or labels. Run scoring separately after predictions are frozen. See [test strategy](TEST_STRATEGY.md).
