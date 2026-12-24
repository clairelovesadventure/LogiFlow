# ADR-003 — Data preservation and transformation audit

**Status** — Accepted

## Context

Rules change and results must remain explainable.

## Decision

Preserve original sources, processed records and transformation and decision history.

## Alternatives

Keeping only current canonical values loses evidence.

## Consequences and review

Storage grows with revisions. Define retention before deployment.

Related [FR-LIN-001](../REQUIREMENTS.md) · [ADR-011](011-processing-lifecycle-and-lineage.md)
