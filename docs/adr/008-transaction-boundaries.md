# ADR-008 — Transaction boundaries

**Status** — Accepted (architectural principle)

## Context

A failed child write must not erase source evidence or commit an incomplete parent.

## Decision

Commit accepted raw artifacts independently. Use a transaction per independent order, ASN or status event including required lines. Commit publication and audit together.

## Alternatives

Per-row commits break invariants. A single batch transaction prevents independent success.

## Consequences and review

Persist diagnostics after rollback. Recheck shared invariants under a lock or version guard. Review locking strategy before concurrent imports.

Related [NFR-REL-001](../REQUIREMENTS.md) · [ADR-005](005-partial-success-batch-processing.md)
