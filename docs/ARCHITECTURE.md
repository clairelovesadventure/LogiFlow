# Architecture and decision index

The accepted design uses a modular monolith in the existing monorepo. Local T1, STATUS and ASN ingestion and exact matching are implemented alongside the derived trip view and Silver quantity reconciliation. Gold publication covers deterministic ASN despatch facts only. AI-assisted publication remains planned. Later slices remain proposed. Nothing is deployed.

## Local T1 REST boundary

[The factory](../backend/api.py) creates an engine at startup and disposes it at shutdown. An injected engine stays caller-owned. POST counts streamed bytes before buffering each chunk and bypasses framework JSON decoding. A worker runs the existing submit_t1 pipeline, including process_t1, preserving independent acceptance and business transactions under ADR-008 and ADR-009.

Synchronous GET handlers use [read queries](../backend/queries.py) in worker threads. Submission reads join optional logical message metadata without interpreting raw input. Order provenance follows the creating submission even after replay. Artifact reads return stored bytes directly. See the [local contract](../README.md#local-t1-api).

## Single STATUS submissions

T1, STATUS and ASN share streamed acceptance, bounded decoding, transaction handling and diagnostic storage. Separate routes select the domain validator before interpreting the payload. Transaction A commits the exact artifact and pending submission. Transaction B uses the existing PostgreSQL transaction advisory lock per source and [STATUS writer](../backend/status_store.py). This serializes decisions across all three message types for one source. It limits same-source throughput while keeping conflicting writes deterministic under READ COMMITTED.

Check both identities before creating a trip. A new trip, event, required reference rows, message mapping and outcome commit together. A write failure rolls them back and triggers a separate best-effort failure update. Event and trip reads follow the creating submission for provenance. Replays retain separate submission histories. Original assertions remain in Silver alongside separate matching decisions.

## Single ASN submissions

Transaction A records `ingestion_type=ASN` alongside the pending submission and original bytes before parsing. One invalid line rejects the entire advice. Under the source lock, the [ASN writer](../backend/asn_store.py) checks message and advice identities. Transaction B commits the header, all lines with assertions, logical mapping and outcome together. A line write failure rolls back the entire unit. A separate best-effort update marks the attempt failed while preserving the original artifact. A crash can leave a pending attempt. Reads follow the creating submission. Matching runs in the same business transaction. Reconciliation runs only on retrieval.

## Advisory candidate REST boundary

The [HTTP models](../backend/ranking_api.py) project typed snapshots from [ranking_store](../backend/ranking_store.py). Only explicit POST refreshes. The shared matching lock serializes refresh with cooperating writers. READ COMMITTED lets a waiting refresh observe the preceding commit. Resource checks, input verification and loading the response happen within that locked transaction. No route reloads observations after the transaction ends.

Each GET uses one REPEATABLE READ transaction. Current lookup verifies the decision and bounded input fingerprint. It distinguishes missing resources from known assertions with stale, absent or unavailable evaluations. Historical queries return stored evidence independently of current eligibility. No candidate becomes an exact link or feeds trip membership, reconciliation or Gold.

## Gold publication and audit

[Publication](../backend/publication.py) extends the shared VERIFIED projection with an order scope and creator checks. Both creation and current reads require the same eligibility projection. A scoped lookup can identify an exclusion. Only verified evidence can establish a fact. The policy requires a unique completed creator per side with the expected ingestion type and no issues. Before JSONB conversion, stream the relevant creator artifacts through the strict T1 and ASN ingestion processors. Require the recomputed T1 order number and complete change sequence to agree with storage. SQL then checks message identities and relevant line values for those verified creators.

The POST service acquires the same transaction advisory lock as matching before reading the order. Under READ COMMITTED, a waiting publication sees the preceding writer's commit. Set-based retirement precedes insertion so a newly eligible line can change targets without two open versions. The lock protects both eligibility evaluations from cooperating matching writers. Shared row locks keep the order and validated creator submissions and artifacts stable through the transaction. Database-triggered events share the transaction. A failure rolls back every transition.

Current reads use REPEATABLE READ so strict artifact verification and the SELECT for facts and exact totals share one snapshot. History uses a separate single-statement projection by canonical ASN line. Separate requests can observe different commits. See [ADR-016](adr/016-despatch-publication.md) for trigger trade-offs, contextual permissions and privileged administrator limits.

## Silver reconciliation under ADR-001

[Shared query stages](../backend/silver_queries.py) expose verified current assertions and creator provenance, then extend them with global ownership and complete advice membership for trip reads. DiTA and [reconciliation](../backend/reconciliation.py) consume these same stages. Order reads skip trip qualification. A scoped lookup alone can explain an exclusion but cannot authorize a quantity.

Each request runs one SELECT. The contribution join uses the canonical ASN line key, so repeated STATUS references never multiply despatch quantities. PostgreSQL computes exact grouped sums, distinct counts, line coverage and findings before independent pagination. The only persisted inputs are existing Silver records, decisions and their lineage. No new tables, derived writes or publication occur. Global scans and large offsets remain potential costs. Separate requests can observe different commits.

## Digital Transport File under FR-DTF-001

The [query adapter](../backend/dita_store.py) uses one read-only SELECT. PostgreSQL gives all collections, counts and coverage the same statement snapshot under READ COMMITTED. No per-record reads, locks on matching writers, stored membership or cache invalidation are required. The database processes global STATUS ownership before filtering by trip. It groups complete advice line sets before paging, then serializes only bounded pages. The [domain policy](../backend/dita.py) evaluates whole-trip structural counts independently of HTTP and storage.

This implements ADR-014 using existing Silver assertions and decisions. The query checks exact.v1 evidence against canonical facts, including targets from before migration 0007. A new matching policy requires explicit read support. Global decision scans and deep offsets can be expensive at scale. Measure before adding indexes or materialized state.

## Exact matching under ADR-014 and FR-MAT-001

[Pure rules](../backend/matching.py) consume one assertion and its scoped T1 observation. The [storage adapter](../backend/matching_store.py) reads only canonical rows and previous decisions. Generator configuration, seeds, private manifests and ground truth are outside the matching path. The [exact.v1 policy](DATA_MODEL.md#exact-matching-policy) records direct evidence. A STATUS link originates at an event reference. DiTA derives trip membership separately. No trip-wide order or ASN links are written.

Transaction A is independent. For a valid unit, Transaction B first acquires PostgreSQL transaction advisory lock (6010, 1), then the existing single-bigint issuer lock. The two-integer key differs from the T1 batch session key (6006, 1). Under READ COMMITTED, a waiting writer sees the preceding commit in its subsequent queries. Either the order is visible to the arriving assertion or the arriving order sees the pending assertion. This serializes even unrelated issuers and limits throughput. A batch releases the matching lock after each child transaction.

Only a newly created canonical record triggers evaluation. A T1 looks up scoped pending or previously unevaluated assertions. Invalid attempts, conflicts and replays add no decisions. Canonical writes, decisions, logical mappings and completion commit together. Any required write failure rolls them back, retaining accepted bytes and the separate failure update.

Revision 0006 adds empty decision storage. Historical revisions 0004 and 0005 accept records without matching. Revision 0007 adds stored generated columns and unique indexes, so allow time for a table rewrite and index builds. Its new checks and foreign keys use PostgreSQL `NOT VALID` to enforce new writes while retaining potentially inconsistent legacy history. Run the [backfill](../README.md#exact-matching) after upgrading. It takes the same lock, loads all canonical assertions in one transaction and compares the current outcome, reason, evidence, rule version, target order and line, and conflict order identity before appending. This in-memory operation is intended for prototype volumes. An interrupted transaction can be retried.

## Bounded T1 batches

The REST worker acquires a non-blocking session lock before writing evidence. [Batch orchestration](../backend/batches.py) pins one PostgreSQL connection. It commits the original bytes and format metadata, checks the entire JSON array or CSV file and stores the detected count before starting children. Each submission acceptance includes its batch link atomically. The existing per-order transaction commits canonical changes and diagnostics. Expected rejections allow the next item to proceed.

The [CSV adapter](../backend/csv_input.py) returns the same bounded input structure as the JSON scanner. A preliminary check limits width before allocating rows and catches bare quotes accepted by Python’s strict CSV reader. A process-local lock protects temporary changes to the standard library field size limit during parsing. The adapter restores that setting on exit. Only structurally accepted records are serialized. Both formats share the session lock, submission path, outcome counts and business keys. A format change cannot create a second canonical order for equivalent facts.

For a CSV-created target, both Gold paths replay the same versioned adapter over the parent artifact. Require the recorded count and logical position to agree and the derived bytes to equal the child exactly, even when normalization would erase a difference. All existing strict child and relationship checks still apply. Publication takes shared locks on the batch and its artifact under the matching lock. Current reads use the existing repeatable-read snapshot. This costs a bounded file scan per relevant order read or publication. Ordinary writes cannot detach or relabel CSV lineage. Privileged database administration remains outside this protection.

A technical failure stops the loop. Failure recording is best effort. Earlier commits survive and manual replay creates a separate import. A process crash can leave received, processing or pending records. The session lock ends on release or disconnect. No automatic resume or background worker exists.

## Components and trust

FastAPI handles REST and Pydantic checks boundary contracts. Ingestion bounds input and records Bronze before parsing. Source adapters produce normalized records with locations. Domain validation, matching and reconciliation use explicit rules independent of HTTP, SQLAlchemy and AI. Application services own transactions. Query services derive the [Digital Transport File](DATA_MODEL.md) from versioned relationships.

Bronze preserves immutable bytes and metadata, using PostgreSQL bytea for T1. Silver keeps invalid parsed inputs and diagnostics separate from valid canonical objects. It also stores findings, candidates and untrusted proposals. Parsing failures link to Bronze diagnostics. Gold exposes only eligible published versions. An analyst view can show unresolved evidence separately.

Use one PostgreSQL database with synchronous SQLAlchemy and Alembic migrations. Python 3.12, uv, Pytest, and Docker Compose are in use. GitHub Actions is planned. Next.js, React, TypeScript and Vitest follow in P1. No new dependency is authorized by this design.

## Processing and recovery

1. Limit input per [requirements](REQUIREMENTS.md). Use internal storage IDs and synthetic data only. Log identifiers and counts without raw payloads or secrets.
2. Record each submission, reuse matching artifact bytes and retain source context. A fingerprint alone cannot skip incomplete work. Enforce scoped business uniqueness in PostgreSQL from the first schema. In-memory locks alone cannot protect concurrent or restarted writers.
3. Commit each independent unit with its outcome and evidence. Roll back failed parent and child writes together. Record failure separately. Stop safely on infrastructure interruption and reconcile committed outcomes on resubmission. Derive counts from persisted outcomes including duplicates and conflicts.
4. Prefer exact scoped order and trip references. Reject contradictory evidence even for unique hits. Rank remaining candidates by supplier, shipment, plant, parts and dispatch dates. Record individual reasons. Keep uncertain links out of trusted totals. Revisit pending references on arrival.
5. Check eligibility per fact and required relationship. Allow only explicitly permitted warnings. Recheck current versions and approval inside the publication transaction. Commit the published version with its audit record or neither.

## Independent lifecycle dimensions

| Dimension | Proposed states and transitions |
|---|---|
| Batch | Received → processing → completed, partial or failed. Interrupted runs require recovery |
| Validation | Pending → valid or invalid, with separate warnings |
| Matching | Exact matching yields matched, conflict, unmatched or pending. A late order can change pending to matched or conflict. Advisory ranking reports ambiguity separately |
| Reconciliation | Pending → consistent, discrepancy or insufficient evidence |
| Review | Pending → approved or rejected. Changed evidence supersedes prior review |
| Publication | Unpublished → published → superseded |

Every important result records source artifact and row or JSON path, run, rule version, result ID and version, timestamp, actor (including system) and reason. Capture before and after values for important changes and all contributing inputs for derived facts. Preserve decision history without full event sourcing.

P1 providers receive only authorized synthetic evidence. Treat email instructions and model responses as untrusted. Store proposal, evidence, target version, model and prompt version. Validate before review and again after approval. No provider writes Gold. Failure leaves deterministic results available.

Local single-user use only. Require authenticated actors and authorized operations before shared deployment. Defer distributed infrastructure until measured needs justify it.

## Decision index

- [ADR-001 — Context-aware data reconciliation](adr/001-context-aware-data-reconciliation.md) · Accepted
- [ADR-002 — Human-in-the-loop AI governance](adr/002-human-in-the-loop-ai-governance.md) · Accepted
- [ADR-003 — Data preservation and transformation audit](adr/003-data-preservation-and-transformation-audit.md) · Accepted
- [ADR-004 — Three logical data layers](adr/004-three-logical-data-layers.md) · Accepted
- [ADR-005 — Partial-success batch processing](adr/005-partial-success-batch-processing.md) · Accepted
- [ADR-006 — Modular monolith](adr/006-modular-monolith.md) · Accepted
- [ADR-007 — Monorepo](adr/007-monorepo.md) · Accepted
- [ADR-008 — Transaction boundaries](adr/008-transaction-boundaries.md) · Accepted (architectural principle)
- [ADR-009 — Idempotency and business identity](adr/009-idempotency-and-business-identity.md) · Accepted (architectural principle)
- [ADR-010 — Trusted data publication](adr/010-trusted-data-publication.md) · Accepted (architectural principle)
- [ADR-011 — Processing lifecycle and lineage](adr/011-processing-lifecycle-and-lineage.md) · Accepted (architectural principle)
- [ADR-012 — Initial runtime and deployment](adr/012-initial-runtime-and-deployment.md) · Accepted (architectural principle)
- [ADR-013 — Synthetic data and ground truth](adr/013-synthetic-data-and-ground-truth.md) · Accepted (architectural principle)
- [ADR-014 — Evidence-based transport matching](adr/014-evidence-based-transport-matching.md) · Accepted (architectural principle)
- [ADR-015 — Bounded T1 batch ingestion](adr/015-bounded-t1-batches.md) · Accepted (architectural principle)
- [ADR-016 — Deterministic despatch publication](adr/016-despatch-publication.md) · Accepted
- [ADR-017 — Advisory candidate ranking](adr/017-candidate-ranking.md) · Accepted

## Bronze dashboard reads

FastAPI validates query parameters and uses [typed responses](../backend/dashboard_api.py). The [read model](../backend/dashboard_queries.py) uses the application engine with a short PostgreSQL READ ONLY, REPEATABLE READ transaction per request. No processing, source decoding, matching locks or publication actions run on retrieval.

One aggregation groups submissions by persisted status and UTC creation day, collapsing all dates outside the 28-day window into one additional group per status. At most 29 × 7 groups reach Python. Exact integer sums across all groups give lifetime totals. The same 28 zero-filled daily counters supply both activity views. Every response validates that the seven outcomes sum to the total.

List count and page queries share a parameterized filter and snapshot. A left join to a single logical message preserves attempts without validated metadata. The separate count works even beyond the last page. Detail reuses the submission evidence join with optional batch adapter metadata and never fetches raw bytes. No per-row lookups are needed.

Exact totals can scan the full table. Literal substring search and deep offsets can also be expensive. The result size is bounded, with no cache or additional indexes. A later request can see new attempts or completed processing. Offset pages can shift between requests and the reference date does not freeze a snapshot.

The Bronze request boundary validates the exact calendar spelling before parsing dates. Dashboard list offsets use decimal strings in both directions so generated TypeScript clients can retain the entire signed-bigint pagination range without passing through a JavaScript number. The server validates canonical digits and the upper bound before binding an exact Python integer to SQL. The bounded page limit remains numeric. Legacy pagination contracts are unchanged.

## Evidence dashboard reads

The [evidence projection](../backend/dashboard_queries.py) uses the same database-enforced READ ONLY, REPEATABLE READ transaction as Bronze. All queries share one connection. No publication or matching write lock, refresh, supersession or audit insert runs. Errors propagate to the existing API error handling. An incomplete read cannot produce a partial success response.

1. Aggregate canonical assertions with `silver_queries.VERIFIED`, shared global trip ownership and order-level reconciliation coverage. Only distinct group keys are needed for coverage. No quantities are summed for this projection.
2. Stream current unresolved exact sources with their latest rank.v1 evaluation headers in fetches of 32. Reconstruct the same source, gate, ordered pool and creator fingerprint used by individual reads. The existing 101-target probe detects overflow. No historical fallback is allowed. A compatible late arrival can immediately remove a previous evaluation from the count.
3. Count retired versions in SQL. Stream all open publication IDs in batches of 32. Restrict creator checks to the corresponding ASN lines and orders. Stream creator records in fetches of 16 and apply the existing strict document parsers, recorded T1 normalization check and CSV parent replay. Use the same SQL eligibility checks and stored-column equality as current published-fact retrieval. Each batch contributes trusted and remaining stale open versions.

Fetch sizes bound application working sets without limiting totals. Database work can still grow substantially. Pool reconstruction can query once per evaluated decision, each Gold batch repeats Silver verification, and batch parents can require repeated reads and CSV decoding. The server may scan or sort large relations. A long read holds its snapshot until all sections finish. Separate requests acquire independent snapshots. No cache or background precomputation is involved.

### Deferred CSV parent replay optimization

Several orders from one CSV batch can cause repeated reads and decoding of the same original file during Gold verification. The existing dashboard timing fixtures contain no CSV parents, so they cannot establish the cost of this work. Revisit reuse only if representative CSV workloads show that repeated parent reads or decoding materially affect request latency or resource use. Measure parent fetches, bytes read, decode time and peak memory alongside end-to-end latency, varying file size and the number of orders sharing a parent. Compare against a baseline with equivalent facts and distinct parents.

Any separately approved optimization must bound retained data, respect the active snapshot and existing publication locks, and preserve adapter version, item count, logical position and exact derived-byte verification. Require identical trusted and stale classifications on valid and corrupted inputs. F03.2.1 introduces no caching or change to verification.
