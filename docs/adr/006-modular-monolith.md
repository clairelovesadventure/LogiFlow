# ADR-006 — Modular monolith

**Status** — Accepted

## Context

One developer needs understandable boundaries and local transactions.

## Decision

Keep backend capabilities in one application with focused modules and explicit dependencies.

## Alternatives

Microservices introduce distributed failure handling before a demonstrated need.

## Consequences and review

Test module contracts and revisit deployment boundaries only with evidence.

Related [NFR-MNT-001](../REQUIREMENTS.md) · [ADR-012](012-initial-runtime-and-deployment.md)
