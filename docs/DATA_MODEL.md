# Proposed conceptual data model

The standalone T1 contract below is implemented. Other message contracts are synthetic proposals. See [field provenance](DOMAIN_RESEARCH.md). Entities describe responsibilities before physical schema design.

## Message contracts

Every structured message carries a source namespace, message ID and type. Store identifiers as strings preserving leading zeros. Scope message ID by source and type. Resolve business references in the issuer's namespace, including when a carrier cites another issuer. Unknown scope prevents automatic resolution.

| Entity | Proposed identity and minimum payload |
|---|---|
| Supplier, Carrier, Plant, Material | Namespace and code per entity type. Supplier may have a fictional DUNS alias |
| TransportOrder (T1) | Issuer and order number, supplier code, plant code, planned dispatch date |
| TransportOrderLine | Parent and line number, part number. Optional collection |
| TransportTrip | Carrier and trip reference when established. Never infer identity from supplier alone |
| TransportStatus | Carrier and event ID, event type and event instant. Trip evidence with zero or more scoped order references and optional supplier DUNS and plant |
| DespatchAdvice (ASN) | Supplier and advice number, plant, actual dispatch date and at least one line |
| DespatchAdviceLine | Parent and line number, part, positive decimal quantity and unit |
| TransportOrderConfirmation (T3, P1) | Issuer and confirmation ID, order reference and response |
| ReconciliationFinding | Finding ID, affected versions, reason, evidence and state |

### Implemented synthetic T1 contract

[process_t1](../backend/t1.py) accepts one UTF-8 JSON object as bytes. For this first contract, source identifies both the message source and order issuer. Message identity is (source, type, message_id) and order identity is (source, order_number). This simplification assumes no intermediary. Replays and conflicting versions are independently valid inputs. The persistent submission service enforces these identities across valid submissions.

Required identifiers are source, message_id, order_number, supplier_code and plant_code. Require type equal to "T1" and dispatch_date as a real calendar date in exact ASCII YYYY-MM-DD form. Optional lines defaults to an empty collection. Each line requires line_number and part_number. Identifiers are nonblank strings with leading zeros preserved. Line numbers are unique by exact string equality. Reject unknown fields and duplicate JSON keys.

Only SYN-A.order-trim.v1 strips outer whitespace from order_number for source SYN-A. Preserve case, punctuation and all other identifier text. Report actual changes with field path, before, after and rule version even if subsequent validation fails. Apply the [limits](REQUIREMENTS.md) of 256 KiB per message, 20 container levels including root, 4,096 characters per text value or key and 500 lines.

Before normalization, check all decoded JSON keys and string values, including nested lines. Reject NUL (nul_character), unpaired surrogates (invalid_unicode) and excessive text (text_too_long). Report an unsafe key at its containing object. Preserve valid Unicode. The synthetic T1 project additionally limits every identifier, including line and part numbers, to **128 UTF-8 bytes** before trimming (identifier_too_long). This is a project choice, independent of VDA requirements. These checks stop at the first violation without truncation, replacement or transformation evidence.

The outcome status is parse_error for decoding, JSON syntax, duplicate keys, depth or message size failures, validation_error for schema and business failures, or valid with an immutable order. Only valid outcomes carry an order. Issue locations use field names and zero-based indexes, with an empty path for the document root. See [manual inputs](../data/fixtures/t1/inputs/valid.json) and [independent expectations](../data/fixtures/t1/expected.json). Valid cases list status, order number and plant. Errors list status, code and path.

## Relationships and evidence

A trip persists across individual status events. A single status message can cite several orders. These references can all be valid simultaneously. Keep shipment references, ASN identity, delivery numbers and delivery note references distinct. T3 confirmation is supplementary.

A trip can group multiple orders, ASNs and status events. P0 permits one established trip per grouped record. A missing group leaves a standalone record. An order can have many confirmations and despatch lines. Each despatch line can reference at most one order line in P0. Defer split allocation across multiple order lines. Never infer all pairwise order-to-ASN links from trip membership.

MatchCandidate records a possible edge, evidence, conflicts, score and rule version. RecordLink records an established typed edge between immutable record versions with decision provenance. Supersede obsolete links and reconsider dependent results. Aggregate each eligible advice line once by material and compatible unit. Keep planned, promised, despatched and received quantities distinct. Report unknown unit conversions as findings.

DigitalTransportFile is a derived trip view. Its completeness is independent of record validity. Without linked ASN evidence it remains incomplete, even with valid orders, status events and T3 confirmations. A candidate ASN does not qualify. Show linked records, ordered events, parties, totals, findings and lineage. Separate unresolved evidence in the analyst view. Trusted retrieval uses eligible published facts and links only.

## Operational records

The first schema enforces uniqueness of canonical orders by (issuer, order number) and logical messages by (source, type, message ID). Keep submission attempts, invalid parsed inputs and conflicting revisions separately so they do not consume canonical identity.

Submission points to a source artifact and processing attempts. A run owns unit outcomes and diagnostics. Keep raw artifact identity distinct from message and business event identity. A proposal references target version and source evidence. Review decisions, publication versions and audit entries retain their own IDs. See [architecture](ARCHITECTURE.md) for transitions and transaction boundaries.

### Implemented T1 persistence

Call submit_t1(database_engine(), raw_bytes) in the backend environment. Reject inputs above 256 KiB before acceptance. Transaction A commits the SHA-256 deduplicated bytea source_artifacts row and a fresh pending submissions row. No raw decoded payload goes into JSONB. Transaction B stores structured issues and validated change evidence with the outcome, logical_messages mapping, transport_orders and transport_order_lines as applicable.

At PostgreSQL READ COMMITTED isolation, a transaction-scoped advisory lock per issuer serializes identity decisions. Unique constraints protect both keys and per-order line numbers. Compare normalized source, order number, supplier, plant, date and the exact line-number to part-number mapping. Ignore encoding, field and line ordering and envelope message ID. A new message ID with identical facts records another mapping to the same order. Reused message IDs with different facts take conflict precedence over order conflicts.

Conflicts preserve new bytes, issue code and changes on the submission without changing the existing mapping. Invalid and conflicting attempts reserve no new identities. Only successfully mapped messages establish comparison baselines. No revision authority or conflict resolution is implemented. A failed second transaction leaves raw evidence and attempts a separate failure update. An outage or crash can leave a pending attempt. Manual resubmission creates a new attempt and rechecks committed effects.

### T1 batch lineage

[Migration 0002_batches](../backend/migrations/versions/0002_batches.py) expands shared binary artifact storage to 10 MiB. SHA-256 deduplication still covers all bytes. Each batch_imports row references one artifact and records receipt, status, completion, file issues and a nullable item count. Invalid structure has no reliable count. A valid array over 1,000 reports its detected length with no item rows.

The batch_items primary key is (batch_id, position), zero-based. Each row has either a unique submission reference or a located oversized-item issue. Follow the submission to the original child bytes and canonical mapping. Child issue paths are relative to that child. Oversize paths contain the array index. The parent preserves all bytes including whitespace around elements. No child status is copied.

Counts group linked submissions by status, include standalone oversize errors under validation_error and subtract attempted positions from a known total for unattempted. Unknown totals have zero reported attempts and no inferred positions. A pending submission has committed acceptance but no final outcome. The items endpoint only lists recorded positions.
