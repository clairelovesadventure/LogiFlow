# Architecture and decision index

The accepted design uses a modular monolith in the existing monorepo. Local T1, STATUS and ASN ingestion are implemented. Later slices remain proposed. Nothing is deployed.

## Local T1 REST boundary

[The factory](../backend/api.py) creates an engine at startup and disposes it at shutdown. An injected engine stays caller-owned. POST counts streamed bytes before buffering each chunk and bypasses framework JSON decoding. A worker runs the existing submit_t1 pipeline, including process_t1, preserving independent acceptance and business transactions under ADR-008 and ADR-009.

Synchronous GET handlers use [read queries](../backend/queries.py) in worker threads. Submission reads join optional logical message metadata without interpreting raw input. Order provenance follows the creating submission even after replay. Artifact reads return stored bytes directly. See the [local contract](../README.md#local-t1-api).

## Single STATUS submissions

T1, STATUS and ASN share streamed acceptance, bounded decoding, transaction handling and diagnostic storage. Separate routes select the domain validator before interpreting the payload. Transaction A commits the exact artifact and pending submission. Transaction B uses the existing PostgreSQL transaction advisory lock per source and [STATUS writer](../backend/status_store.py). This serializes decisions across all three message types for one source. It limits same-source throughput while keeping conflicting writes deterministic under READ COMMITTED.

Check both identities before creating a trip. A new trip, event, required reference rows, message mapping and outcome commit together. A write failure rolls them back and triggers a separate best-effort failure update. Event and trip reads follow the creating submission for provenance. Replays retain separate submission histories. Order assertions remain in Silver without matching or publication.

## Single ASN submissions

Transaction A records `ingestion_type=ASN` alongside the pending submission and original bytes before parsing. One invalid line rejects the entire advice. Under the source lock, the [ASN writer](../backend/asn_store.py) checks message and advice identities. Transaction B commits the header, all lines with assertions, logical mapping and outcome together. A line write failure rolls back the entire unit. A separate best-effort update marks the attempt failed while preserving the original artifact. A crash can leave a pending attempt. Reads follow the creating submission. Matching and reconciliation remain deferred.

## Bounded T1 batches

The REST worker acquires a non-blocking session lock before writing evidence. [Batch orchestration](../backend/batches.py) pins one PostgreSQL connection. It commits receipt, checks the complete array and stores the detected count before starting children. Each submission acceptance includes its batch link atomically. The existing per-order transaction commits canonical changes and diagnostics. Expected rejections allow the next item to proceed.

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
| Matching | Pending → matched, ambiguous, conflict or unmatched. Late evidence triggers reassessment |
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
