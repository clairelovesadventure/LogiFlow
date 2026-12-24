# ADR-002 — Human-in-the-loop AI governance

**Status** — Accepted

## Context

Extracted claims may be unsupported.

## Decision

Treat AI output as untrusted proposals. Require schema and business checks, evidence and human approval for AI business data. Keep providers replaceable.

## Alternatives

Direct model updates bypass accountability.

## Consequences and review

Preserve review history and deterministic operation without a provider. Reviewer permissions need definition before P1.

Related [FR-AI-001](../REQUIREMENTS.md) · [ADR-010](010-trusted-data-publication.md)
