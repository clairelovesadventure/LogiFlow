# ADR-005 — Partial-success batch processing

**Status** — Accepted

## Context

Independent records may succeed despite neighboring errors.

## Decision

Allow partial success across independent units while respecting transactions and cross-record invariants.

## Alternatives

Whole-file rollback discards valid work. Unconditional row commits can break dependent groups.

## Consequences and review

Return explicit unit outcomes and batch totals. Domain boundaries require review.

Related [NFR-REL-001](../REQUIREMENTS.md) · [ADR-008](008-transaction-boundaries.md)
