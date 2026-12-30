# Test and evaluation strategy

Proposed checks for [requirements](REQUIREMENTS.md). T1, STATUS and ASN domain, PostgreSQL persistence and [REST integration tests](../backend/tests/test_api.py) are implemented. Independent exact.v1 development evaluation is implemented. Development comparison is complete. Held-out comparison remains planned.

Run the [complete locked suite](../README.md#local-development) with TEST_DB_PASSWORD and the isolated PostgreSQL 16 service. TestClient exercises receipt locations, stored issues and changes, byte fidelity, replay, conflicts, provenance and invalid IDs. HTTPX streams chunks with a misleading length to check early rejection. Tests also omit Content-Length, count stored rows after rejection and simulate a checkout failure to verify sanitized responses.

## Exact baseline verification

[Manual rule cases](../data/fixtures/matching/expected.json) give kind, reference overrides, expected outcome and reason. The base order is O1 / 007 at P1 for S1 with line 01 and material A. [Domain tests](../backend/tests/test_matching.py) keep this evidence independent of the generator. [Sequence expectations](../data/fixtures/matching/sequence.json) list current outcomes after each arrival, ordered by STATUS event and position then ASN and line number.

[PostgreSQL tests](../backend/tests/test_matching_postgres.py) exercise two issuers, leading zeros, split despatches, late matches and contradictions, replays, concurrent arrivals, failure rollback on each route, migration from populated 0005, repeat backfill and paginated REST provenance. Direct SQL tests attempt to substitute another issuer, order number or existing line, including changes to both target and evidence. Upgrade a populated 0006 schema with target-only errors and verify one corrective decision per reference, unchanged history and zero writes on repeat. Check observed creator provenance for conflicts and null provenance on earlier pending decisions. Count current matched decisions separately from historical rows. Run the [locked suite](../README.md#local-development) with PostgreSQL 16. Held-out scoring remains planned.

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

## Development baseline

Use the [development commands](../README.md#evaluate-exactv1-on-development-inputs) for the frozen exact.v1 baseline. The [runner](../backend/evaluation/runner.py) accepts a generated dataset ID and an optional `--candidates` flag. The stager checks one-based arrival order, routes, instance paths and exact message inventory. It rejects symlinked messages. It copies only arrival.json and the listed raw messages, makes files and directories read-only and processes that copy. Neither the runner nor its input loader imports the generator or scorer. Malformed message bytes reach the declared submission service unchanged.

This is operational separation. A process with the same account could change permissions or access other workspace paths. Use a separate account or filesystem sandbox with only the staged input, required runtime code, test credentials and a fresh output directory for enforced isolation. The runner has no access to split metadata through its input contract. Select development deliveries explicitly. The scorer checks the development split before opening labels. No held-out scoring or tuning was performed.

Each run verifies logiflow_test and PostgreSQL major version 16 before creating a unique schema and applying existing migrations. All processing transactions use that schema. Schemas remain available for inspection. There is no database reset. An infrastructure exception aborts the run without a completion marker. Failed attempts can leave partial files and schemas. Start a new run instead of reusing them.

The runner submits sequentially and exports every instance outcome and issue in arrival order. Only final current decisions at the end of the stream enter predictions. A late match replaces its initial pending observation. Predictions sort by relationship kind and stable source key. STATUS uses carrier, event ID and zero-based reference position. ASN uses supplier issuer, advice number and line number. Targets use order issuer and number plus the order line for ASN. No database IDs, run identifiers or timing fields enter prediction comparisons.

Freeze the raw input SHA-256 inventory, its canonical JSON digest, prediction digest, timing digest, rule version, runtime versions and source fingerprint. The fingerprint covers the runner, staging helper, processing modules, migrations and lockfile, including uncommitted content. The [scorer](../backend/evaluation/scorer.py) verifies the completed run and staged hashes, independently checks original inputs, labels and canonical config against the private manifest, and validates instance, replay and fault inventories, submission completeness and decision structure. It records a separate scorer fingerprint. SHA-256 checks detect inconsistencies given a trusted manifest and freeze record. They provide no authentication against an operator rewriting all artifacts.

### Scoring units

- Clean truth counts every directed edge in the independent pre-fault graph, including hidden targets and invalidated messages. True negatives contribute no positive edge. Each STATUS reference counts separately.
- Observable truth retains only explicit and pending_then_explicit positives at the same final cutoff. Both views score all distinct predicted links. An automatic link on a source outside observable positives is counted separately as unsupported, even when it happens to match a hidden clean target. Wrong targets incur both FP and FN against an existing positive. Duplicate predictions are reported separately and do not inflate link counts.
- Coverage counts distinct eligible STATUS events and ASNs with at least one link. Eligibility comes from labels, independent of actual submission success. Include ambiguous, contradictory, unknown-scope and genuine negative messages. Exclude T1 targets, invalid records and replay occurrences. Reference coverage uses eligible source slots. Partial messages have some but not all eligible slots linked. Abstentions are eligible slots without a link. The report separates labeled observations from production outcomes and reasons.
- A missing eligible decision counts as a missing decision and an abstention. Each missed positive edge adds a false negative in its applicable truth view. A well-formed automatic link from an unknown source counts as a false positive in both views and an unsupported link. Include it in the declared relationship type and the `unexpected` fault and observation slices without expanding eligibility. A missing decision list or a malformed prediction still fails artifact verification.
- Report pooled counts, per-type scores, fault and observation slices. Faults apply to the affected message, so both references on a delayed STATUS are included in its slice. JSON null means N/A for a zero denominator. Detailed submission statuses, invalid and replay counts are distinct from link metrics. See [manual checks](../backend/tests/test_evaluation.py).

### Measured development results

Each Tiny repetition used the same 30 instances, including two replays. Demo used 300 including 20 replays. Rates below use the formulas in Metrics. The two Tiny repetitions are reported once for accuracy.

| Profile and truth | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| Tiny clean | 9 | 0 | 11 | 100% | 45% | 62.07% |
| Tiny observable | 9 | 0 | 0 | 100% | 100% | 100% |
| Demo clean | 90 | 0 | 110 | 100% | 45% | 62.07% |
| Demo observable | 90 | 0 | 0 | 100% | 100% | 100% |
| Demo STATUS clean | 60 | 0 | 20 | 100% | 75% | 85.71% |
| Demo ASN clean | 30 | 0 | 90 | 100% | 25% | 40% |

Tiny covered 6/16 eligible messages and 9/19 references. Demo covered 60/160 messages (37.5%) and 90/190 references (47.37%). Demo STATUS covered 30/30 events, and ASN covered 30/130 advices. Each type recovered all its observable positives. Neither profile produced unsupported automatic links, incorrect targets, duplicate links, final pending decisions or partial STATUS events.

Demo had 240 creations, 20 duplicates, 30 validation errors and 10 parse errors. Tiny had 24, 2, 3 and 1 respectively. No submission status differed from the labeled expectation. Demo excluded 40 invalid messages and 20 replay occurrences from coverage. Invalid timestamps removed 20 clean event links. Missing fields, invalid quantities and malformed JSON each removed 10 clean ASN links. The 100 eligible abstentions comprised 40 ambiguous hidden targets, 10 unknown issuers, 10 contradictions and 40 genuine negatives. The first three categories account for the remaining 60 clean misses. The 10 delayed STATUS events ultimately yielded all 20 expected links. These controlled fault frequencies explain why full observable recall coexists with limited clean recall.

### Timing and reproduction

Single sequential worker on an Apple M4 Pro with 24 GiB host RAM, Python 3.12.12 and local Docker PostgreSQL 16.16. No explicit warm-up. Measure each single-message service call with perf_counter_ns, including acceptance, validation, matching and commits. Nearest-rank p50 and p95 use all outcomes. Throughput divides arrivals by elapsed submission-loop time. Staging, migrations, final export, HTTP and scoring are excluded. Same-machine repetition, caching and database activity can affect timings. There is no production capacity or real Volkswagen accuracy claim.

| Run | Samples | Seconds | Messages/s | p50 ms | p95 ms |
|---|---:|---:|---:|---:|---:|
| Tiny A | 30 | 0.262854 | 114.13 | 8.697 | 14.009 |
| Tiny B | 30 | 0.261582 | 114.69 | 8.629 | 13.649 |
| Demo | 300 | 3.267559 | 91.81 | 11.288 | 16.214 |

Both Tiny prediction files compared byte-for-byte equal with SHA-256 `881b133690a556cf195a48f43d6375f11a4b64b6188cd399b230577f18cbaf33`. Demo prediction SHA-256 was `f2db8de45b7d930a4e76e9fc710e1ab8e0bffedf00382a0847e820067dd6dcb7`. All three shared source fingerprint `5b8abcf527229d6fd1b52791866898d94f2f00efb0eb96fc400c7683c5153494`. Run-specific schema names, inventories and samples remain in ignored output directories.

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

## Candidate REST regression coverage

[HTTP tests](../backend/tests/test_ranking_api.py) use isolated PostgreSQL 16 schemas. Check idempotent POST, read-only GET, empty history, ties, conflicts, overflow, unavailable creator evidence and exact decision transitions. Commit a late order between source and pool queries. The active read retains its original snapshot and the next read suppresses stale recommendations. Verify historical evidence remains available. Check required OpenAPI discriminators, nested decimal identities above 2^53, maximum signed bigint IDs and offsets, malformed resources, pagination and sanitized failures. These tests exercise advisory behavior without scoring any dataset.

## Candidate retrieval evaluation

The [optional runner phase](../backend/evaluation/candidate_export.py) starts after the last baseline submission and the final exact prediction snapshot. It refreshes each current unresolved assertion in the dedicated schema and checks the current fingerprint and evaluation identity before export. A failure aborts completion. An assertion resolved by a late order contributes no historical pending recommendation. The runner compares final exact predictions again after candidate processing. Retrieval cannot establish a relationship or affect DiTA, reconciliation or Gold.

The deterministic `candidate-predictions.v1` document names `rank.v1` and `exact.v1`. Its evaluations use the baseline business keys, one per ASN line or STATUS reference. Rows include outcome, reason, bounded pool size, overflow flag, top tie count and target keys with integer scores and competition ranks. Sort sources by business key and targets by descending score then business key. Use neither generated IDs nor timestamps. Measure candidate elapsed time separately with perf_counter_ns, including inventory lookup, refresh, current verification, projection and ordering. Each latency sample covers one refresh through projection. Timing excludes file writes and scoring.

The completion marker binds both new read-only files by SHA-256, records the evaluation count and extends the runner fingerprint to include ranking, storage and export code. The [offline scorer](../backend/evaluation/candidate_scorer.py) verifies the baseline freeze, candidate files, versions, counts, timing and row structure before opening development labels. It reuses independent input, manifest, label and graph verification. Duplicate source or target identities, invalid business keys, inconsistent outcome, pool size, score, tie count or semantic rank fail validation. A valid inventory with missing or unexpected predictions is still scored. Existing operational isolation and trusted-manifest limitations apply.

### Cross-artifact integrity

Before writing candidate files, the runner requires a one-to-one correspondence between the final unresolved exact sources and exported evaluations, including blocked and empty results. Both sides use complete business keys. Candidate scoring checks both verified inventories before loading private manifests or labels. Duplicate final source keys or a candidate evaluation for an already matched decision invalidate the candidate run. Baseline-only scoring retains its independent anomaly handling.

The candidate report's `inventory` compares artifacts independently of the label-based `missing` and `unexpected` diagnostics. It lists `missing_evaluations` for unresolved exact decisions without an evaluation and `orphan_sources` for evaluations absent from the final exact inventory. It records `missing_count`, `orphan_count` and `orphan_recommendations`. Raw outcome and proposal diagnostics retain orphan rows. Coverage, retrieval recall and both Top-K bounds exclude orphan targets in every slice. Missing and orphan predictions for labelled positives therefore earn zero hits without shrinking either denominator.

The manual regression holds the labelled positive and correct target fixed while varying the frozen source inventories. A matched source fails before label access, an orphan and a missing evaluation receive zero credit, and a valid unique top target earns guaranteed credit. Runner checks also cover substitutions with the same row count.

### Predeclared denominators

The [metrics](../backend/evaluation/candidate_metrics.py) use final labels independently of ingestion success and exported decisions. Count each STATUS position separately. Both populations report their denominator, proposed and retrieved counts, coverage, retrieval recall and raw hits at each K.

| Label | Treatment |
|---|---|
| ambiguous, unknown_scope | Primary and broader positives |
| incompatible_order | Broader positives only, including blocked contradictions |
| unmatched | Genuine negative denominator |
| explicit, pending_then_explicit | Baseline positives outside candidate eligibility |
| Invalid messages and replays | Count separately by occurrence, exclude from retrieval denominators |

For each true target, best position equals one plus the number of strictly higher scores. Worst position equals the number scoring at least as high. At K in 1, 3 and 5, optimistic hits require best position at most K and guaranteed hits require worst position at most K. Divide each count by the full population size. Missing, blocked, overflowing, empty or wrong-only results give zero hits. Undefined rates are JSON null. Two indistinguishable top candidates containing the true target give one optimistic and zero guaranteed hits at K=1 regardless of display order.

Expected identities comprise broader positives and negatives. Report missing and unexpected identities explicitly. Abstentions count expected identities without proposals, including missing predictions. Outcome counts describe returned expected evaluations. Ambiguity rate uses nonempty expected evaluations. Negative proposal rate counts negatives with any proposal divided by all negatives. Unsupported recommendations count individual proposals outside the primary population. Wrong targets count nontruth alternatives on broader positives. These diagnostics can overlap. Report overall, relationship type, observation and fault slices. Candidate retrieval earns no automatic matching credit.

[Manual regressions](../backend/tests/test_candidate_evaluation.py) exercise tie boundaries, missing and malformed predictions, stable exports with different surrogate IDs, stale suppression, frozen checksums, processor isolation and preservation of trusted results. FR-EVAL-001 remains open pending the approved held-out comparison.

## Development comparison

Task 016.5 used commit `3fbe54883b0a6790c8bafb690f1ef14d1a8e0adf`, unchanged `exact.v1` and `rank.v1`, and the original Task 015 development deliveries. Tiny used seed 7111 and Demo 7381. All five sequential runs used fresh retained PostgreSQL 16 schemas. All predictions and timings were frozen and verified before either scorer ran. No run failed. No thresholds or weights changed.

Exact files compared byte-identically across the three Tiny runs and across the two Demo runs. Both input inventories and exact prediction hashes matched the earlier Task 015 runs. Tiny candidate bytes also matched across repetitions. Overall, type, observation and fault metrics agreed within each repeated comparison. Counts below describe each profile once.

### Automatic matching at final cutoff

| Profile | Truth | TP | FP | FN | Precision | Recall | F1 |
|---|---|---:|---:|---:|---:|---:|---:|
| Tiny | Clean | 9 | 0 | 11 | 100% | 45% | 62.07% |
| Tiny | Observable | 9 | 0 | 0 | 100% | 100% | 100% |
| Demo | Clean | 90 | 0 | 110 | 100% | 45% | 62.07% |
| Demo | Observable | 90 | 0 | 0 | 100% | 100% | 100% |

Message coverage was 6/16 and 60/160 (37.5%). Reference coverage was 9/19 and 90/190 (47.37%). STATUS recovered 6/8 and 60/80 clean references, including all 2 and 20 delayed references. ASN recovered 3/12 and 30/120. All eligible STATUS events were fully linked. No unsupported automatic links, incorrect targets, duplicate links or decisions, missing decisions or submission outcome mismatches occurred.

Tiny and Demo had respectively 24 and 240 creations, 2 and 20 duplicate submissions, 3 and 30 validation failures and 1 and 10 parse failures. Replays added no links. Invalid event times removed 2 and 20 STATUS edges. Missing fields, invalid quantities and malformed JSON each removed 1 and 10 ASN edges. Remaining clean misses are the broader positives below.

### Advisory retrieval at final cutoff

Each K column gives optimistic / guaranteed hit counts over N. Coverage counts sources receiving proposals. Retrieval counts sources whose true target appeared anywhere. These populations differ from automatic matching denominators.

| Profile | Population | N | Coverage | Retrieval | K=1 | K=3 | K=5 |
|---|---|---:|---:|---:|---:|---:|---:|
| Tiny | Primary | 5 | 5/5 | 5/5 | 5 / 1 | 5 / 5 | 5 / 5 |
| Tiny | Broader | 6 | 5/6 | 5/6 | 5 / 1 | 5 / 5 | 5 / 5 |
| Demo | Primary | 50 | 50/50 | 50/50 | 50 / 10 | 50 / 50 | 50 / 50 |
| Demo | Broader | 60 | 50/60 | 50/60 | 50 / 10 | 50 / 50 | 50 / 50 |

All 10 Tiny and 100 Demo unresolved references were ASN lines. STATUS candidate recall is undefined. Unfaulted hidden references produced 4 and 40 two-way top ties, each containing one wrong alternative. Unknown issuer faults produced 1 and 10 correct singletons. Ambiguity was 80% of nonempty results. Primary optimistic / guaranteed Recall@1 was 100% / 20%. Broader Recall@1 was 83.33% / 16.67%. Both bounds at K=3 and K=5 were 100% primary and 83.33% broader.

Contradictions blocked 1 and 10 positives. Genuine negatives received 0/4 and 0/40 proposals. Together these accounted for 5/10 and 50/100 abstentions. There were 4 and 40 wrong candidate targets, all tied alternatives inside the primary population. Unsupported recommendations, overflow, insufficient evidence outcomes, missing or unexpected predictions, missing evaluations, orphan sources and orphan recommendations were all zero. Candidate retrieval established no links.

### Measured phase timings

Apple M4 Pro, 24 GiB RAM, macOS 15.1.1 arm64, Python 3.12.12 and local PostgreSQL 16.16 aarch64. The baseline phase measures messages. The candidate phase measures unresolved references including refresh and verification. Rates divide sample count by phase seconds. Nearest-rank percentiles use the raw nanosecond samples retained in the ignored run directories.

| Run | Phase | Samples | Seconds | Units/s | p50 ms | p95 ms |
|---|---|---:|---:|---:|---:|---:|
| Tiny control | Ingestion | 30 | 0.175555 | 170.89 | 5.952 | 10.040 |
| Tiny A | Ingestion | 30 | 0.172521 | 173.89 | 5.941 | 8.591 |
| Tiny A | Candidates | 10 | 0.077914 | 128.35 | 7.673 | 8.491 |
| Tiny B | Ingestion | 30 | 0.190044 | 157.86 | 6.133 | 8.981 |
| Tiny B | Candidates | 10 | 0.070478 | 141.89 | 7.101 | 8.160 |
| Demo control | Ingestion | 300 | 1.642708 | 182.63 | 5.777 | 7.781 |
| Demo candidates | Ingestion | 300 | 1.794876 | 167.14 | 6.211 | 8.215 |
| Demo candidates | Candidates | 100 | 1.081169 | 92.49 | 9.904 | 16.101 |

The fixed order, small samples, caches and shared local resources limit timing comparisons. Only one Demo candidate run was measured. These synthetic single-line development scenarios contain deliberately indistinguishable alternatives and no unresolved STATUS examples. They cannot establish production capacity, real-world accuracy or held-out performance.

### Reproducibility fingerprints

SHA-256 values below cover canonical input inventories, deterministic files and the runtime source sets. Candidate mode additionally fingerprints ranking and export code. Run IDs, schemas and raw samples stay in ignored artifacts.

| Artifact | SHA-256 |
|---|---|
| Tiny canonical configuration | `c3785f44254999f77f459e121eda5502d83d22616f2d0270a979d4676ee83803` |
| Tiny input inventory | `1c617b879dc477ecad5a7d4ecb2c190d140c8d8e7b6633ab65a66ed5b108502a` |
| Tiny exact predictions | `881b133690a556cf195a48f43d6375f11a4b64b6188cd399b230577f18cbaf33` |
| Tiny candidate predictions | `b6bc40959cebc6e5cc22c6cde3a7d9ae510e62dd6a3c654533ac80fd2a0776d8` |
| Demo canonical configuration | `d1dc0ed319519c4f886f5b5ed07220fcdb0ef1a105c0e359fc688dc2e34081db` |
| Demo input inventory | `9b6620b93e585362c2da5adc20f09f76276df95af8940d9d1a04eb6a016df94e` |
| Demo exact predictions | `f2db8de45b7d930a4e76e9fc710e1ab8e0bffedf00382a0847e820067dd6dcb7` |
| Demo candidate predictions | `36ab87ed39c81955696579ae4a98a1f805e0aa8d00db4d807f2fc6039440f283` |
| Baseline runner | `af9ce476d93c5d924a3327a310f4260a1487aeae9c5d6efdeb34e7a18580b2bf` |
| Candidate-enabled runner | `9abc9e31734d688f1616ebcda821644202761a5ae91a7b8a81a211e5cd4f2944` |
| Exact scorer | `4dafababaf172dbe1b864f0807facb9ac121bb5d529fa032b6a85cc72cdf6326` |
| Candidate scorer | `f319f969615c3b7041d861cf92bc6f5d0b5c9724b8b92f4988300c85a33b978e` |
| uv.lock | `37da4ed0eed7edf0e3b0fa291063276db10df487423989053c33fd3673aabbe7` |

## Bronze dashboard

Run [dashboard regressions](../backend/tests/test_dashboard.py) with the full locked PostgreSQL 16 suite. Manual expectations cover all seven outcomes, replay versus creation, JSON and CSV lineage, rejected items, UTC boundary instants, zero buckets, weekly sums and literal source filtering. Tests exercise tied timestamps, empty pages, bigint strings, unknown metadata, OpenAPI and sanitized failures. They verify transaction settings, commit a second attempt between count and page reads, and compare operational results before and after dashboard retrieval. The frontend fixture tests remain independent until integration.

The dashboard request tests reject Unix timestamps, datetime strings, invalid dates and noncanonical offsets. They cover leap days, calendar window limits, offsets around the JavaScript safe integer boundary, signed-bigint overflow, filtered empty pages and the generated OpenAPI parameter schemas. Independent lineage tests use literal JSON and CSV envelopes, hand-authored expected child bytes and distinct identity ranges in a fresh test schema. They compare stored bytes and child SHA-256 digests, including a rejected message with unknown identity and a replay that reuses the original logical message and order.

## Silver and Gold dashboard

Run [evidence regressions](../backend/tests/test_dashboard_evidence.py) in the locked PostgreSQL 16 suite. The tests use hand-authored orders, events and advices with independent counts. They check missing and inconsistent decisions, repeated trip associations, partial order coverage, incompatible units, stale fingerprints, tied and blocked evaluations, late evidence, overflow, publication lifecycle and strict CSV and original-document checks. They compare resource reads before and after the dashboard, inspect database transaction settings and commit an order and publication on separate connections during a read. A 35-fact, 35-evaluation case crosses the 32-row processing boundary.

For a local cost check, issue ten sequential TestClient GETs after the initial request in each of `test_empty_and_schema` and `test_full_traversal`. Time the complete GET with a monotonic timer and count SQLAlchemy cursor executions starting with SELECT or WITH. Exclude fixture setup, initial request and transaction-control statements.

| PostgreSQL 16.16 fixture | Samples | Median | Range | SELECT/WITH executions on last request |
|---|---:|---:|---:|---:|
| Empty | 10 | 8.92 ms | 8.40–11.04 ms | 4 |
| One order, 70 ASN lines, 35 current evaluations and 35 open facts | 10 | 82.76 ms | 69.12–92.79 ms | 43 |

These observations include local application and serialization time. They exclude external HTTP transport, concurrent load and CSV replay in the timed fixtures. SQL execution counts exclude cursor fetch round trips. These measurements do not establish production latency or capacity.

### Evidence snapshot and batch regression controls

The dashboard observer registers temporary SQLAlchemy Engine listeners for one TestClient request across all engines. It records connections and transaction starts, then probes PostgreSQL read-only mode, isolation, backend PID and snapshot alongside the application transaction identity. Only the explicitly tagged concurrent fixture writer is exempt. The observer skips probing transaction setup statements to avoid acquiring an early snapshot. Listeners are removed on context exit, including failure paths. Negative controls require detection of an independent read-write connection, an independent read-only connection and two transactions on the same connection. The concurrent writer check verifies that changes become visible on the next request.

The mixed candidate fixture exercises 66 decisions in three fetches. Four have stale latest evaluations despite older matching fingerprints, and four more have changed source observations. Of 58 current evaluations, 55 are ambiguous and three are uniquely ranked. Test-only ascending and descending ordering verifies each identity exactly once regardless of the database's native source order.

The Gold fixture checks two passes over open version IDs in groups of 32, 32 and 2, across two orders. Changed decisions, invalid creator evidence and corrupted artifacts make positions 15, 17, 31, 33, 63 and 65 stale. Positions 16, 32, 64 and 66 stay trusted. Expected counts are 60 trusted, six stale open and two superseded. These are publication traversal positions, independent of the order in which PostgreSQL returns creator documents. The audit event count remains 70.
