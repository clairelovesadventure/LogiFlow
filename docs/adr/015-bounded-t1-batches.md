# ADR-015 — Bounded T1 batch ingestion

**Status** — Accepted at the architectural principle level for Task 006

## Context

A malformed envelope can invalidate the entire input. Once the envelope is known to be complete, each synthetic T1 order is an independent business unit under ADR-005 and ADR-008.

## Decision

Commit the original artifact and import before decoding. Validate the entire UTF-8 array with the standard JSON decoder, retaining exact value slices. Delegate each bounded child to the single-message service. Commit its position with submission acceptance. Keep the existing separate business transaction. Derive counts from persisted links and submission outcomes. Record a located rejection instead of accepting an oversized child.

Use a non-blocking PostgreSQL session advisory lock across commits on one connection. Its two-integer namespace is separate from transaction-scoped issuer locks. Release in a finally block and invalidate the connection if cleanup fails.

## Alternatives and consequences

Reserializing decoded objects loses duplicate keys and byte evidence. A batch-wide transaction would discard independent successes. Process-local locks cannot coordinate separate instances. The selected design buffers bounded input and occupies a worker and database connection throughout processing. It requires direct PostgreSQL sessions or session pooling. Transaction pooling is incompatible.

Stop on infrastructure failure. Preserve completed units and attempt a separate failure update. A crash can leave an unfinished import. Replay creates a new attempt under ADR-009. No automatic recovery.

Related [requirements](../REQUIREMENTS.md) — FR-ING-002, FR-IDM-001, NFR-REL-001 and NFR-PERF-001.
