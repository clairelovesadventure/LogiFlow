# ADR-004 — Three logical data layers

**Status** — Accepted

## Context

Original, processed and trusted information have different consumers.

## Decision

Separate immutable Bronze, processed Silver and trusted Gold logically.

## Alternatives

A single undifferentiated dataset obscures trust. Separate services add operational cost.

## Consequences and review

Readers must select the correct trust level. Physical representation remains open.

Related [FR-PUB-001](../REQUIREMENTS.md) · [ADR-010](010-trusted-data-publication.md)
