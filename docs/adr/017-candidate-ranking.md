# ADR-017 — Advisory candidate ranking and Silver history

**Status** — Accepted for Tasks 016.1 and 016.2

## Context

An unresolved assertion can support several plausible targets. Even a unique high score cannot establish the link required by ADR-014 or authorize publication under ADR-016. Late arrivals can change the best candidate without changing the exact decision.

## Decision

Keep the pure `rank.v1` policy in `ranking.py`. Use `ranking_store.refresh(engine, decision_id)` explicitly. Acquire the matching transaction lock before loading a current unresolved `exact.v1` decision. Retain the domain's abstentions. Reject absent or ambiguous creator provenance. No ingestion hook or downstream consumer reads these recommendations.

Filter ASN order lines by supplier, plant, part and every asserted order key component. Filter STATUS order headers by number and any asserted issuer and plant. Compare identifiers directly within the synthetic namespaces. The first 101 eligible targets in business-key order suffice to detect overflow. At 101, store an overflow evaluation with no recommendations. The size is then a lower bound. Changes beyond that boundary can leave the same overflow result. A return to 100 or fewer requires a fresh evaluation.

Scores are integer evidence weights. ASN weights are 25 for order number, 15 for issuer, 10 for line, 15 for supplier, 10 for plant and 15 for part. Dispatch dates add 10 on the same day, 6 one day apart, 3 two or three days apart and 0 otherwise. STATUS weights are 40 for number and 30 each for issuer and plant. Missing observations contribute nothing. Hard contradictions exclude targets. Dates are soft evidence. Equal scores share a competition rank. Display position has no business meaning.

Store the evaluation and all scored candidates in one transaction. Typed foreign keys bind each evaluation to its exact assertion and each target to an order or order line. Preserve observation snapshots, creator submission and artifact identities and per-feature evidence. Database triggers check creator links and final counts and reject ordinary updates, deletion and truncation. Downgrade refuses populated history.

Compare the latest evaluation for the decision and policy with a SHA-256 fingerprint of deterministic JSON covering the source, exact evidence, retrieval mode and ordered bounded pool including creator identities. Unchanged refreshes reuse that evaluation. A change followed by a return to previous inputs can create a new historical version. `current` repeats the comparison under repeatable read and returns no result for stale or unavailable inputs. `history` lists headers by assertion across decision versions. `historical` retrieves stored detail by evaluation ID.

## Consequences

Rechecking the pool costs a query on reads but avoids stale unique recommendations and avoids coupling ingestion to cache invalidation. The shared lock serializes refreshes even for unrelated assertions. The result bound does not bound database scan cost. Creator checks assume validated canonical data and immutable artifacts. Ordinary write protections assume trusted application writers and cannot prevent privileged database changes. Task 016.3 exposes explicit refresh, verified current reads and historical inspection through the [REST API](../../README.md#advisory-candidate-evaluations). Task 016.4 adds an optional frozen export at the final arrival cutoff. The independent [retrieval scorer](../TEST_STRATEGY.md#candidate-retrieval-evaluation) reports optimistic and guaranteed Recall@K from score groups against fixed label populations. Candidate hits grant no automatic matching credit. Development and held-out comparisons remain deferred.
