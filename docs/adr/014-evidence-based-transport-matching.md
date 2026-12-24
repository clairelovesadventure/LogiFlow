# ADR-014 — Evidence-based transport matching

**Status** — Accepted (architectural principle)

## Context

Incomplete references can yield several plausible orders.

## Decision

Establish an exact scoped baseline first. Treat a status event as trip-level evidence. Resolve each explicit order reference independently before ranking alternatives for a single unresolved reference. Rank alternatives with recorded evidence. Abstain on contradictions or ambiguity. Treat scores as heuristic unless calibrated.

## Alternatives

Selecting the highest score unconditionally risks false links.

## Consequences and review

Keep candidate promotion manual pending evaluation and policy approval. Compare with baseline and evaluate AI separately under the [test strategy](../TEST_STRATEGY.md).

Related [FR-MAT-002](../REQUIREMENTS.md) · [ADR-001](001-context-aware-data-reconciliation.md)
