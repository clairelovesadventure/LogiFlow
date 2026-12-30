# Vertical slices

The T1 prerequisite and local slices 1–8 are implemented. Slice 9 implements Silver reconciliation and audited deterministic publication of verified ASN lines. Slice 10 implements bounded flat T1 CSV ingestion. Slice 11 implements the deterministic development baseline. Slice 12 implements advisory rank.v1, immutable Silver evaluation history and the [candidate REST API](../README.md#advisory-candidate-evaluations). Task 016.4 adds optional frozen candidate export and independent tie-aware scoring. Task 016.5 completed the [five-run development comparison](TEST_STRATEGY.md#development-comparison). Exact predictions were unchanged. Demo guaranteed Recall@1 was 10/50 on primary positives and 10/60 including contradictions. FR-EVAL-001 stays open through the approved held-out comparison. AI-assisted publication and later slices remain planned. Obtain approval for implementation and dependencies. Every slice includes automated domain and integration checks appropriate to its [requirements](REQUIREMENTS.md), documentation and a review checkpoint. See [test strategy](TEST_STRATEGY.md).

## P0 core platform

### Prerequisite — T1 contract and manual fixtures

Before backend work, specify the synthetic JSON contract and independently hand-author small inputs and expected outcomes for valid, invalid, malformed, replay and conflicting cases. Keep expected outcomes outside processing inputs.

### 1. Transport Order JSON to REST

FR-ING-001, FR-NRM-001, FR-VAL-001, FR-IDM-001, FR-API-001, FR-LIN-001, NFR-SEC-001, NFR-MNT-001.

- Accept one bounded synthetic T1 object. Preserve original bytes and metadata independently before parsing.
- Apply a versioned normalization rule and validate required fields. Retain the original value and a located issue for invalid fields. Trace malformed accepted bytes to a parsing error.
- Enforce scoped business uniqueness in the first schema and test competing inserts. Persist the processed order and any required lines atomically in PostgreSQL. Verify a failed line write leaves no partial order.
- Retrieve by REST ID with canonical fields, state, issues and provenance. Verify 404 for unknown ID. Retrieval does not imply Gold eligibility.
- Demonstrate these outcomes with manual fixtures through an automated REST-to-PostgreSQL integration test and document reproducible local setup.

### Subsequent slices

| Slice | Demonstrable exit condition | Requirements |
|---|---|---|
| 2 | Implemented — Replays are harmless and conflicting revisions visible | FR-IDM-001 |
| 3 | Implemented — Bounded T1 JSON arrays preserve independent successes. See slice 10 for CSV | FR-ING-002, NFR-REL-001, NFR-PERF-001 |
| 4 | Implemented — Synthetic STATUS events retain UTC event time, separate receipt time, trip provenance and unresolved order references | FR-ING-001, FR-VAL-001 |
| 5 | Implemented — ASN lines and unresolved assertions persist atomically. Replays preserve exact despatched quantities | FR-IDM-001, NFR-REL-001 |
| 6 | Implemented — Tiny and Demo reproduce T1, STATUS and ASN scenarios with isolated labels, exact fault counts and disjoint splits | FR-SYN-001, NFR-REP-001 |
| 7 | Implemented — Exact scoped STATUS and ASN decisions include late arrivals, current links, history and backfill | FR-MAT-001 |
| 8 | Implemented — DiTA derives unique trip membership, structural completeness and paginated evidence | FR-DTF-001 |
| 9 | Implemented — Read-only Silver order and trip quantity reconciliation | FR-REC-001 |
| 9 | Implemented — Gold publication and audit for verified direct ASN despatch facts | FR-PUB-001, FR-LIN-001 |
| 10 | Implemented — Synthetic flat T1 CSV and JSON agree for equivalent orders with zero or one detail. Gold verifies CSV derivation | FR-ING-002 |
| 11 | Implemented — Reproducible exact.v1 development baseline with frozen predictions and independent [scoring](TEST_STRATEGY.md#development-baseline). FR-EVAL-001 remains open through slice 12 | FR-SYN-001, FR-EVAL-001 |
| 12 | Ranked candidates and frozen baseline compared on held-out data | FR-MAT-002, FR-EVAL-001 |

## Operations dashboard

- F01–F02.1 implemented the responsive frontend and interaction tests using synthetic fixtures.
- F03.1 implemented the [Bronze read API](../README.md#bronze-dashboard-api) for submission counts, rolling UTC activity, filtered pages and evidence inspection.
- F03.2 implemented the [evidence dashboard API](../README.md#silver-and-gold-dashboard-api) with verified Silver assertions, current advisory evaluations, revalidated Gold versions and overlapping exception categories.
- Later integration will connect typed clients and presentation adapters to the live endpoints. The dashboard continues to use synthetic fixtures until then.

## P1 AI-enabled portfolio demo

13. Link T3 confirmations to orders (FR-ING-003).
14. Generate synthetic email evidence independently of labels (FR-SYN-001, FR-ING-003).
15. Validate proposal schemas and evidence (FR-AI-001).
16. Demonstrate authorized review and stale decision rejection with manual proposals (FR-AI-001, NFR-SEC-001).
17. Integrate approved extraction with deterministic fallback (FR-AI-002).
18. Measure AI-assisted changes separately (FR-EVAL-001, FR-AI-002).
19. Expose findings and review history in the dashboard (FR-AI-002).
20. Reproduce the [project scenario](PROJECT_SPEC.md) with and without AI (FR-DTF-001, FR-AI-002).
