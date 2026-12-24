# ADR-013 — Synthetic data and ground truth

**Status** — Accepted (architectural principle)

## Context

No proprietary datasets are authorized. Evaluation needs independent labels.

## Decision

Generate clean relationships before faults using versioned seeded configurations. Isolate labels and held-out scenarios from processing. Maintain independent manual fixtures.

## Alternatives

Deriving truth with production matching logic rewards shared errors.

## Consequences and review

Publish reproducible synthetic assumptions, keep scoring isolated and review split leakage before evaluation. See [generation contract](../SYNTHETIC_DATA_SPEC.md).

Related [FR-SYN-001](../REQUIREMENTS.md) · [ADR-014](014-evidence-based-transport-matching.md)
