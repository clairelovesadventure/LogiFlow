# LogiFlow project specification

**Version 0.2.0** · 2026-12-24 · Architecture principles accepted

## Purpose

Build an extensible platform that turns heterogeneous business data into explainable, trusted information. Start with automotive inbound transport matching. Keep deterministic processing useful without AI. Develop in small increments that the Lead Engineer can independently explain, test and extend.

The [engineering guidelines](../AGENTS.md) govern implementation. [ADR-001 through ADR-014](ARCHITECTURE.md) are accepted at the architectural principle level. Detailed schema and runtime defaults remain proposals. All capabilities below are planned.

## First use case

A carrier reports a trip serving two transport orders. Two despatch advices arrive separately. One cites an order directly. The other shares a supplier and plant with both orders. A single trip status cites both orders before the second arrives.

Preserve each message, validate it independently and link the explicit reference when consistent. Keep the ambiguous advice unresolved and reconsider the pending reference when its order arrives. Show established links and their evidence in a derived Digital Transport File. A later email promising more goods cannot increase despatched or received quantities.

Analysts investigate conflicts, operations staff inspect trips, stewards review proposals and integrators retrieve records via REST. These personas describe intended workflows. Initial use is local and single-user.

## Milestones and success

- **P0 core platform** — Process synthetic Transport Orders, Transport Status and Despatch Advice through JSON and CSV adapters. Demonstrate safe retries, partial success, explainable matching, trusted publication and lineage. Reproduce the scenario above locally with documented setup, automated tests and a measured exact-match baseline against isolated labels.
- **P1 AI-enabled portfolio demo** — Add supplementary Transport Order Confirmation, synthetic emails, evidence-backed extraction, human review and a dashboard. Demonstrate rejection and stale-approval handling, continued operation without a provider and a separate AI evaluation.
- **Deferred** — Purchase orders, delivery call-offs, complex allocations, industry adapters, background workers and advanced retry orchestration. Revisit only with concrete requirements.

No proprietary Volkswagen or Audi data, certified VDA or EDIFACT support, ERP replacement, warehouse operations, real-time tracking, autonomous AI decisions or enterprise deployment. This independent prototype has no manufacturer affiliation.

See [requirements](REQUIREMENTS.md), [domain evidence](DOMAIN_RESEARCH.md), [architecture](ARCHITECTURE.md) and [roadmap](ROADMAP.md).
