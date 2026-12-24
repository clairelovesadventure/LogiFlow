# ADR-007 — Monorepo

**Status** — Accepted

## Context

API, UI and documentation evolve together.

## Decision

Maintain backend, frontend, infrastructure and documentation in one repository.

## Alternatives

Separate repositories add coordination for cross-cutting changes.

## Consequences and review

Keep tooling scoped by component. CI paths can evolve with working components.

Related [NFR-REP-001](../REQUIREMENTS.md) · [ADR-006](006-modular-monolith.md)
