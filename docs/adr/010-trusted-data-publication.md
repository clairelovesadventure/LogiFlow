# ADR-010 — Trusted data publication

**Status** — Accepted (architectural principle)

## Context

Independent verified facts can coexist with unresolved proposals.

## Decision

Automatically publish eligible deterministic facts. Block errors, unapproved warnings and missing required links for affected data. Exclude pending and rejected AI claims. Revalidate approved claims against current versions before publication.

## Alternatives

Reviewing an entire trip for every proposal delays unrelated facts.

## Consequences and review

Version the eligibility rules and keep publication atomic with audit. Approve warning allowlist before release.

Related [FR-PUB-001](../REQUIREMENTS.md) · [ADR-002](002-human-in-the-loop-ai-governance.md)
