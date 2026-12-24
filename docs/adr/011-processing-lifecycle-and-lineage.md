# ADR-011 — Processing lifecycle and lineage

**Status** — Accepted (architectural principle)

## Context

A valid record can remain unmatched or unpublished.

## Decision

Use independent state dimensions and preserve versioned evidence as defined in the [architecture](../ARCHITECTURE.md). Keep invalid parsed records distinct from valid canonical objects in Silver and unparseable input in Bronze with diagnostics.

## Alternatives

One status loses information. Full event sourcing adds reconstruction complexity.

## Consequences and review

Record before and after values for important changes and preserve earlier decisions. Review retention later.

Related [FR-LIN-001](../REQUIREMENTS.md) · [ADR-003](003-data-preservation-and-transformation-audit.md)
