# ADR-016 — Deterministic despatch publication

**Status** — Accepted for Task 013

## Context

ADR-008 requires atomic publication and audit. ADR-010 permits an independent fact to qualify despite unrelated uncertainty. ADR-011 separates lifecycle from validation, and ADR-014 requires direct evidence. A carrier event cannot establish receipt or an ASN line relationship.

## Decision

An explicit order POST runs automatic `publication.v1` eligibility. Ingestion never publishes. One fact represents one canonical ASN line and its verified current `exact.v1` target order line. Use the existing Silver verification query and require unambiguous creating submissions and supporting artifacts on both sides. Check the original ASN position, assertion and business values and the T1 line. Follow recorded T1 normalization. Fail closed on missing, inconsistent or unsupported evidence.

The validation warning allowlist is empty. Any issue on either creating submission blocks that creator's dependent facts. The only permitted contextual conditions are missing comparison quantities, multiple units retained separately, absent or disputed trip membership, and unresolved sibling lines unrelated to the direct match. They grant no authority to convert units, assign trips or infer fulfilment or receipt.

Acquire the matching transaction lock before lookup. Retire obsolete open versions for the order and prior targets of newly eligible lines. Insert missing versions in the same transaction. Use one partial unique index on the open ASN line identity. An unchanged version produces no transition. PostgreSQL guards permit only initial publication and a single supersession. An AFTER trigger inserts one system event per transition. The triggers enforce lifecycle and recording. Eligibility belongs to the application query.

Current reads join stored open versions to the same eligibility projection on every snapshot field. An obsolete decision immediately removes its fact from current reads. Subsequent POST records supersession and any replacement. History follows the ASN line across versions, independent of present eligibility.

## Alternatives and consequences

A supersession flag alone would expose stale facts between runs. Recomputing from Silver alone would expose unpublished evidence. Rechecking artifacts and current decisions costs read time. The existing lock also serializes unrelated issuers, avoiding a second locking protocol.

Application-only audit inserts could be omitted by another writer. Triggers cover ordinary row writes and roll back failed audit inserts, at the cost of implicit PostgreSQL behavior and extra migration tests. Trigger nesting guards are specific to the current direct write path. These protections assume trusted writers, immutable Bronze and append-only decision history. Privileged administrators can disable triggers, alter constraints or replace data. This is no tamper-proof ledger. No shared-user authentication, external audit service or automated refresh is included.

Related [requirements](../REQUIREMENTS.md) — FR-PUB-001, FR-LIN-001 and NFR-REL-001.
