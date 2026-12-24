# ADR-012 — Initial runtime and deployment

**Status** — Accepted (architectural principle)

## Context

Early workloads are synthetic and bounded.

## Decision

Use synchronous SQLAlchemy, one PostgreSQL database and bounded synchronous processing under a local single-user assumption. Require authentication and authorization before shared use.

## Alternatives

Queues and distributed persistence add operational dependencies.

## Consequences and review

Measure before scaling. Defer Redis, Celery, vector databases, RAG and advanced retries. Review limits after benchmarking.

Related [NFR-PERF-001](../REQUIREMENTS.md) · [ADR-006](006-modular-monolith.md)
