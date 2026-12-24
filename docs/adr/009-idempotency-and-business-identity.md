# ADR-009 — Idempotency and business identity

**Status** — Accepted (architectural principle)

## Context

File identity differs from business identity.

## Decision

Detect duplicate bytes with SHA-256. Record each submission. Enforce scoped event uniqueness in PostgreSQL from the first persistent schema. Process-local locks alone are insufficient. Reuse completed effects, resume missing work safely and flag different facts under an existing key without overwriting.

## Alternatives

File-only deduplication misses re-encoded events.

## Consequences and review

P0 needs safe resubmission even without automatic retries. Confirm issuer namespaces and revision authority.

Related [FR-IDM-001](../REQUIREMENTS.md) · [ADR-008](008-transaction-boundaries.md)
