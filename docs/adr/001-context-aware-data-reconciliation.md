# ADR-001 — Context-aware data reconciliation

**Status** — Accepted

## Context

A valid message can disagree with another source.

## Decision

Separate validation, entity resolution and business reconciliation. Record contextual evidence for findings.

## Alternatives

Treating every difference as invalid loses legitimate partial activity.

## Consequences and review

Distinguish promised, despatched and received amounts. Quantity policy remains domain-specific.

Related [FR-REC-001](../REQUIREMENTS.md) · [ADR-014](014-evidence-based-transport-matching.md)
