# Test and evaluation strategy

Proposed checks for [requirements](REQUIREMENTS.md). T1, STATUS and ASN domain, PostgreSQL persistence and [REST integration tests](../backend/tests/test_api.py) are implemented. Evaluation remains planned.

Run the [complete locked suite](../README.md#local-development) with TEST_DB_PASSWORD and the isolated PostgreSQL 16 service. TestClient exercises receipt locations, stored issues and changes, byte fidelity, replay, conflicts, provenance and invalid IDs. HTTPX streams chunks with a misleading length to check early rejection. Tests also omit Content-Length, count stored rows after rejection and simulate a checkout failure to verify sanitized responses.

## Exact baseline verification

[Manual rule cases](../data/fixtures/matching/expected.json) give kind, reference overrides, expected outcome and reason. The base order is O1 / 007 at P1 for S1 with line 01 and material A. [Domain tests](../backend/tests/test_matching.py) keep this evidence independent of the generator. [Sequence expectations](../data/fixtures/matching/sequence.json) list current outcomes after each arrival, ordered by STATUS event and position then ASN and line number.

[PostgreSQL tests](../backend/tests/test_matching_postgres.py) exercise two issuers, leading zeros, split despatches, late matches and contradictions, replays, concurrent arrivals, failure rollback on each route, migration from populated 0005, repeat backfill and paginated REST provenance. Direct SQL tests attempt to substitute another issuer, order number or existing line, including changes to both target and evidence. Upgrade a populated 0006 schema with target-only errors and verify one corrective decision per reference, unchanged history and zero writes on repeat. Check observed creator provenance for conflicts and null provenance on earlier pending decisions. Count current matched decisions separately from historical rows. Run the [locked suite](../README.md#local-development) with PostgreSQL 16. Ranking, ambiguity evaluation and held-out scoring remain planned.

## Synthetic generator

Run `cd backend && uv run --locked pytest -q tests/test_synthetic.py` without a database. [Generator tests](../backend/tests/test_synthetic.py) regenerate all four profiles and splits in temporary directories, compare bytes and recompute SHA-256 digests. A pinned Tiny development manifest digest detects drift across runs. Review any change to the experiment contract and version it before updating that expectation.

Tests use production validators only as contract checks. They independently check graph references, per-line quantity totals, replay bytes, delayed targets, contradiction evidence, invalid issue paths, file and manifest allowlists, seed separation, disjoint populations and structural variants. They also exercise impossible counts, traversal, symlinks and existing destinations. Manual fixtures remain independent.

Use only the generated input subtree during ingestion. Directory separation and ignore rules do not enforce permissions against the same operating system user. Before future scoring, isolate the processor from configs, private manifests and labels, freeze predictions and verify checksums with a separate evaluator. No scoring is implemented.

## Synthetic ASN

The [domain tests](../backend/tests/test_asn.py), [API and storage tests](../backend/tests/test_asn_postgres.py) and [transaction tests](../backend/tests/test_asn_transactions.py) cover this slice. Run the [independent sequence](../data/fixtures/asn/expected.json) against PostgreSQL. Three pieces, five pieces and replay must leave exactly two advices with separate quantities. Check mixed units line by line, including maximum precision and fractional KG. Verify original bytes before parsing, equivalent encodings, conflicting concurrent writes, unchanged assertions after a late order and creating provenance. Force a second line failure and inspect every affected table. Exercise database constraints directly and upgrade populated T1 and STATUS data.

## Implemented STATUS coverage

Run the [manual sequence](../data/fixtures/status/expected.json) in order against one fresh schema. Each row lists input stem and outcome followed by event ID, UTC time and scoped pairs for creations or diagnostic code and optional path for failures. Repeating one uses the same bytes. reordered adds a new logical message.

[Domain tests](../backend/tests/test_status.py) cover strict timestamps, immutable values, identifier safety and cardinality. [PostgreSQL and HTTP tests](../backend/tests/test_status_postgres.py) exercise the fixture sequence, concurrent writes, rollback on the second reference, provenance and an upgrade from populated T1 storage. The before case verifies unchanged assertions after a later T1. Read exact decisions separately from persisted assertions.

## Independent tests

Before the first backend slice, prepare hand-authored inputs and expected outcomes separately from [generated datasets](SYNTHETIC_DATA_SPEC.md). Write expected results manually, independent of generator output and production rules. Add tests in each [slice](ROADMAP.md).

| Layer | Manual case | Expected outcome |
|---|---|---|
| Domain | Same order number in two issuer scopes | Only the referenced scope resolves |
| Domain | Two equally supported orders or a conflicting explicit reference | Ambiguous or conflict respectively, zero automatic links |
| Domain | One trip event citing two compatible orders | Two links, one event and one trip |
| Domain | Valid trip records with only a candidate ASN | File remains incomplete |
| Domain | Status before order | Pending then one established edge on arrival |
| Domain | Unknown part alias and different quantity units | No guessed alias or combined total |
| PostgreSQL | Fail second required line while another unit succeeds | Affected canonical unit rolls back, independent unit and raw evidence survive |
| PostgreSQL | Replay after interruption or submit competing event inserts | One effect per scoped event, conflicting revision retained |
| PostgreSQL | Audit insert fails during publication | No trusted version committed |
| REST | Malformed accepted bytes, missing field, unknown ID | Parse error, Silver validation issue, 404 respectively |
| End-to-end | Two orders, two ASNs, replay and unrelated pending email | No duplicate totals or unsupported links. Verified facts remain publishable |
| P1 review | Invalid output, rejected proposal or changed target after approval | No publication from any of these proposals |

Test every ingestion boundary, source retrieval, reprocessing lineage and a denied attempt to read labels from the processing context. Use PostgreSQL for transaction tests. Run domain tests without infrastructure. Add Vitest for P1 review actions.

## Comparison protocol

1. Develop on manual and development scenarios. Freeze code, thresholds, configuration and split hashes before held-out scoring. Check for overlapping entities and scenario variants. Never tune on held-out errors. Retire a split used for tuning.
2. Run A using exact scoped references and conflict checks. Run B on identical inputs with evidence ranking. Score automatic links separately from suggested candidates and reviewed links. Report candidate recall at a declared rank cutoff so ranking can improve even when automatic policy stays fixed.
3. P1 run C adds AI proposals to B. Hold structured inputs constant and disclose extra email evidence. Compare pre-review suggestions and post-review outcomes separately. Record provider, model, prompt version and extraction errors. Never attribute human decisions to automatic matching.
4. For multi-order statuses count each referenced edge independently and report partially resolved messages separately. Freeze predictions before the independent evaluator reads labels. Report per relationship type, profile and fault category plus pooled counts. Prefer abstention over false automatic links. Investigate every false automatic link before expanding coverage.

## Metrics

Score distinct directed links by source, target and relationship type at the same end-of-run cutoff. TP, FP and FN count correct, extra and missed links against clean truth. Report observable-only results separately. An incorrect target incurs both FP and FN. Report raw counts and denominators. Undefined ratios are N/A.

| Measure | Calculation |
|---|---|
| Precision, recall, F1 | TP/(TP+FP), TP/(TP+FN), 2TP/(2TP+FP+FN) |
| False automatic links | Automatic FP count and fraction of all automatic links |
| Automatic coverage | Eligible messages with an automatic link / eligible messages |
| Unmatched rate | Eligible messages without an established link / eligible messages, split by pending, ambiguous, conflict and unmatched |
| Human review rate | Distinct messages routed to review / eligible messages. Report completed reviews separately |
| Validation and duplicate detection | Separate precision and recall for located issue codes and duplicate occurrences against independently labeled cases |
| Throughput and latency | Completed message outcomes per elapsed second and p50/p95 per artifact and message from acceptance to recorded outcome |
| Lineage coverage | Published versions with all required provenance / published versions |

Predeclare eligible messages as valid, distinct records requiring the evaluated relationship, including genuine negatives. Report excluded invalid and duplicate counts. Record hardware, versions, batch sizes, warm-up, repetitions and failures for timing runs.

Proposed gates on designated fixtures are 100% correct clean unique references, blocking issue detection and published lineage coverage, zero false automatic links on ambiguity or conflict cases, zero duplicate effects and zero unauthorized AI publication. Set broader performance and quality thresholds after baseline measurement.

## Bounded batch verification

[Manual inputs and expectations](../data/fixtures/batches/expected.json) cover mixed outcomes, replay, malformed envelopes, wrong roots, invalid UTF-8 and duplicate keys. [Boundary recipes](../data/fixtures/batches/boundaries.json) specify sizes and independent expectations without committing large payloads. Tests construct padding and repeated elements in memory.

[Envelope tests](../backend/tests/test_batches.py) check exact UTF-8 slices and full structural validation. [PostgreSQL API tests](../backend/tests/test_batch_api.py) check artifact retrieval, counts, pagination, replay, competing sessions, streaming limits and failure recovery. Temporary constraints in isolated schemas force link and child failures. Check for both absence of orphan submissions and survival of earlier successes.

### Synthetic CSV

Use the [manual file and expectations](../data/fixtures/csv/) and independent T1 JSON fixture. [Parser tests](../backend/tests/test_csv.py) check BOM, all supported line endings, quoted delimiters, doubled quotes, embedded newlines, leading zeros, zero or one detail, malformed input, width, record counts and exact derived byte limits. Verify no serialization before complete structural acceptance.

[PostgreSQL tests](../backend/tests/test_csv_postgres.py) exercise raw parent and child retrieval, an oversized item followed by a valid row, 10 MiB and one byte over, invalid business rows, conflicts, replay and equivalent submissions in both format orders. Pause each route while holding the batch lock and require 409 from the other. Upgrade existing JSON history, verify CSV link protection and refuse downgrade. Publish a CSV-created order after a multiline record, then alter the parent so only the pre-normalization bytes differ. Both current retrieval and the next publication must exclude it. Run the complete locked PostgreSQL 16 suite with JSON and Gold regressions.

## Digital Transport File

Run `cd backend && uv run --locked --env-file ../.env pytest -q` with the isolated PostgreSQL 16 service. [Domain cases](../backend/tests/test_dita.py) vary events, orders, coverage and blocking findings independently. [REST and database cases](../backend/tests/test_dita_postgres.py) use hand-authored submissions and inspect both trips in a dispute. They cover late arrivals, repeated references, replay, withdrawn matches, missing and inconsistent evidence, partial and split advices, unrelated records, creator lineage and independent page bounds. Count SELECTs for a populated response and verify totals and completeness beyond the last page.

## Silver quantity reconciliation

[Manual expectations](../data/fixtures/reconciliation/expected.json) precede the [PostgreSQL and REST cases](../backend/tests/test_reconciliation.py). Run the complete locked suite on PostgreSQL 16 as described above. Verify 3 + 5 plus replay, equivalent encodings, distinct equal quantities, invalid attempts, conflicting revisions, fractional KG, sums above the input limit and independent mixed-unit groups. Inspect contributor identities, original submission and artifact, current decision and version.

Exercise uncovered lines, missing comparisons after ARRIVED, late targets, superseded matches, inconsistent evidence and an incorrect pre-0007 target. Compare order and trip results for incomplete, disputed and spanning advices. Check repeated STATUS evidence, bounded pages and unchanged full counts under PostgreSQL read-only transactions. Keep the matching and DiTA regressions in the same suite.

## Deterministic Gold publication

Run the complete locked suite on the isolated PostgreSQL 16 service. [Hand-authored expectations](../data/fixtures/publication/expected.json) and [REST and database tests](../backend/tests/test_publication.py) cover exact split and fractional amounts, large sums, original units, independent sibling lines, disputed trips, replay, creator identity, malformed or swapped artifacts, normalization, missing evidence and blocking issues. Check counts across bounded pages and keep newly ingested Silver lines outside current Gold.

Append a new matching decision, verify immediate invisibility, then force the replacement audit insert to fail after retirement. Assert the original version remains open and no transition survives. Retry and inspect the complete event sequence. Replace an obsolete legacy target under another order and verify shared ASN-line history. Exercise two concurrent requests while a matching transaction holds the shared lock. Test upgrade from populated 0007, wrong-target constraints, immutable snapshots, append-only audit and downgrade refusal in disposable test schemas.
