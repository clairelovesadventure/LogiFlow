# Proposed conceptual data model

The standalone T1, STATUS and ASN contracts below are implemented. Other message contracts are synthetic proposals. See [field provenance](DOMAIN_RESEARCH.md). Entities describe responsibilities before physical schema design.

## Message contracts

Every structured message carries a source namespace, message ID and type. Store identifiers as strings preserving leading zeros. Scope message ID by source and type. Resolve business references in the issuer's namespace, including when a carrier cites another issuer. Unknown scope prevents automatic resolution.

| Entity | Proposed identity and minimum payload |
|---|---|
| Supplier, Carrier, Plant, Material | Namespace and code per entity type. Supplier may have a fictional DUNS alias |
| TransportOrder (T1) | Issuer and order number, supplier code, plant code, planned dispatch date |
| TransportOrderLine | Parent and line number, part number. Optional collection |
| TransportTrip | Carrier and trip reference when established. Never infer identity from supplier alone |
| TransportStatus | Carrier and event ID, event type and event instant. Trip evidence with zero or more scoped order references and optional supplier DUNS and plant |
| DespatchAdvice (ASN) | Source and advice number, plant, actual dispatch date and at least one line |
| DespatchAdviceLine | Parent and line number, part, positive decimal quantity and unit |
| TransportOrderConfirmation (T3, P1) | Issuer and confirmation ID, order reference and response |
| ReconciliationFinding | Finding ID, affected versions, reason, evidence and state |

### Implemented synthetic T1 contract

[process_t1](../backend/t1.py) accepts one UTF-8 JSON object as bytes. For this first contract, source identifies both the message source and order issuer. Message identity is (source, type, message_id) and order identity is (source, order_number). This simplification assumes no intermediary. Replays and conflicting versions are independently valid inputs. The persistent submission service enforces these identities across valid submissions.

Required identifiers are source, message_id, order_number, supplier_code and plant_code. Require type equal to "T1" and dispatch_date as a real calendar date in exact ASCII YYYY-MM-DD form. Optional lines defaults to an empty collection. Each line requires line_number and part_number. Identifiers are nonblank strings with leading zeros preserved. Line numbers are unique by exact string equality. Reject unknown fields and duplicate JSON keys.

Only SYN-A.order-trim.v1 strips outer whitespace from order_number for source SYN-A. Preserve case, punctuation and all other identifier text. Report actual changes with field path, before, after and rule version even if subsequent validation fails. Apply the [limits](REQUIREMENTS.md) of 256 KiB per message, 20 container levels including root, 4,096 characters per text value or key and 500 lines.

Before normalization, check all decoded JSON keys and string values, including nested lines. Reject NUL (nul_character), unpaired surrogates (invalid_unicode) and excessive text (text_too_long). Report an unsafe key at its containing object. Preserve valid Unicode. The synthetic T1 project additionally limits every identifier, including line and part numbers, to **128 UTF-8 bytes** before trimming (identifier_too_long). This is a project choice, independent of VDA requirements. These checks stop at the first violation without truncation, replacement or transformation evidence.

The outcome status is parse_error for decoding, JSON syntax, duplicate keys, depth or message size failures, validation_error for schema and business failures, or valid with an immutable order. Only valid outcomes carry an order. Issue locations use field names and zero-based indexes, with an empty path for the document root. See [manual inputs](../data/fixtures/t1/inputs/valid.json) and [independent expectations](../data/fixtures/t1/expected.json). Valid cases list status, order number and plant. Errors list status, code and path.

### Implemented synthetic STATUS contract

[process_status](../backend/status.py) accepts one UTF-8 JSON object under the T1 byte, depth, text, identifier and duplicate-key limits. No trimming or case conversion applies. Unknown fields fail validation. This independent design takes inspiration from VDA 4945's purpose only. No formal VDA field, code or JSON mapping is claimed.

```json
{
  "source": "SYN-C", "message_id": "M1", "type": "STATUS",
  "event_id": "E1", "trip_reference": "T1", "event_type": "PICKUP",
  "event_time": "2026-03-01T12:00:00+02:00",
  "order_references": [{"order_number": "001", "order_source": "SYN-O"}]
}
```

All top-level fields shown are required. The issuer source (typically a synthetic carrier) scopes both event_id and trip_reference independently. Allowed event_type values are PICKUP, IN_TRANSIT and ARRIVED. No event sequence is inferred or enforced. Optional nullable identifiers shipment_number, supplier_duns and plant_code record evidence on the event.

Use ISO 8601 `YYYY-MM-DDTHH:MM:SS[.ffffff]` with uppercase Z or a signed HH:MM offset. Use ASCII digits and one to six digits when fractions are present. Calendar dates and clock times must be valid. The normalized instant must fit Python's UTC datetime range. The example represents 10:00 UTC. Submission created_at records system receipt independently. The artifact retains the original representation.

order_references is an array of 0–500 objects. Each requires order_number. Missing or null order_source means unknown, even when source is known. Each (order_number, order_source) pair must be unique, including unknown scope. Equal numbers in different scopes are independent. References require no existing orders. A later order submission leaves these assertions unchanged.

### STATUS storage and replay

[Revision 0003_status](../backend/migrations/versions/0003_status.py) reuses the t1_identifier domain. transport_trips is unique by (source, trip_reference) and transport_status_events by (source, event_id). Composite foreign keys enforce issuer consistency. status_order_references preserves first-accepted positions, with NULLS NOT DISTINCT uniqueness and no order foreign key. logical_messages retains (source, message_type, message_id) uniqueness and the T1 foreign key. A check requires exactly order_id for T1 or status_event_id for STATUS. Existing rows need no backfill. Downgrade refuses populated trips to protect history.

[Revision 0004_ingestion_type](../backend/migrations/versions/0004_ingestion_type.py) records the requested ingestion_type in Transaction A before parsing, including T1 batch children. Historical rows use their logical message type or a T1 batch link. Unknowns stay null. Shared bytes and payload fields cannot establish the requested route. SubmissionDetail.message_type remains null without a logical message.

Trip reads use PostgreSQL LIMIT and OFFSET ordered by (event_time, id) within trip_id, supported by a composite index. The total counts all events in the trip. Pagination is stable for unchanged data. Late events can shift offsets between requests.

Compare the trip, event type, UTC instant, optional evidence and unordered set of scoped references within event identity. Equivalent replays return duplicate. A new message ID with the same facts adds a mapping only. A changed mapping or facts under a known message produces message_conflict first. Different facts under an existing event with a fresh message produce event_conflict. Both preserve the attempt and diagnostics without changing canonical data or reserving a new mapping.

### Implemented synthetic ASN contract

[process_asn](../backend/asn.py) accepts one UTF-8 object under the T1 decoding and identifier limits without trimming. This independent synthetic design draws only on the purpose of VDA 4987 and claims no formal compliance. See the [multi-line example](../data/fixtures/asn/inputs/many.json).

Require `source`, `message_id`, `type` equal to `ASN`, `advice_number`, `supplier_code`, `plant_code`, an actual `dispatch_date` in strict YYYY-MM-DD form and 1–500 `lines`. Optional nullable `shipment_number`, `delivery_number`, `delivery_note_number` and `supplier_duns` are independent identifiers. Reject duplicate keys, unknown fields and duplicate line numbers.

Each line requires `line_number`, `part_number`, `quantity` and `unit`. Use a positive decimal string with 1–12 ASCII integer digits and an optional decimal point followed by 1–6 digits. Signs, spaces, exponents, JSON numbers and nonfinite values fail validation. PCE requires whole pieces (including "3.000"). KG allows fractions. These are reported actual despatches. Plans, promises and goods receipts are separate facts. Ingestion performs no conversion or summation.

A line may contain one `order_reference` with required `order_number` and nullable or omitted `order_source` and `line_number`. Missing scope stays unknown. The three assertion columns on the line have no T1 foreign key. A later T1 can change a separate decision while the original assertion stays intact.

[Revision 0005_asn](../backend/migrations/versions/0005_asn.py) keys advices by (source, advice_number) and lines by (asn_id, line_number). PostgreSQL NUMERIC without a declared precision or scale with explicit magnitude, scale and unit checks preserves Python Decimal values without rounding. The first accepted position determines display order. Replay compares all header facts and line facts by number, ignoring encoding, line order and decimal scale. A fresh message ID with equal facts adds only a mapping. A reused (source, type, message_id) with inconsistent facts or a different advice yields message_conflict. Changed facts for an existing advice with a fresh message ID yield advice_conflict. Neither conflict replaces facts or reserves a fresh identity. Each logical message references exactly one issuer-consistent target of its type. Downgrade refuses any ASN submission or canonical advice.

## Exact matching policy

The ADR-014 baseline `exact.v1` uses exact canonical strings, including leading zeros. Each STATUS reference independently targets one TransportOrder by (order_source, order_number). Each ASN line independently targets one TransportOrderLine by that pair plus the asserted order line number. Multiple despatches or lines can cite the same target. Zero STATUS references yield zero decisions. Every ASN line receives a decision, even without an assertion.

| Condition in precedence order | Outcome | Reason |
|---|---|---|
| No order assertion | unmatched | missing_order_reference |
| Unknown issuer | unmatched | missing_order_source |
| ASN assertion lacks a line number | unmatched | missing_order_line_number |
| Complete key, order absent | pending | order_not_found |
| Order present, requested line absent | conflict | order_line_not_found |
| Comparable evidence disagrees | conflict | supplier_mismatch, part_mismatch or plant_mismatch |
| Exact key and compatible evidence | matched | exact_reference |

Never default the issuer to the sender. Compare plant on STATUS when supplied. Compare supplier code, material part number and plant code on ASN, recording all contradictions in that order and using the first as the reason. Shared supplier, plant and material comparison namespaces are **synthetic project assumptions** without verified VDA mappings. Supplier DUNS and supplier codes are distinct. Planned and actual dates may differ. T1 has no planned quantity, so no quantity comparison is possible.

[0006_exact_matching](../backend/migrations/versions/0006_exact_matching.py) stores decisions in matching_decisions. Composite foreign keys identify either (status_event_id, reference_position) or (asn_id, asn_line_number). Positions are zero-based in the creating event. Only matched rows carry target_order_id. Matched ASN rows additionally require target_line_number within that order. Evidence retains the asserted key and comparable observations. The API follows the creating submissions to source and established target artifact IDs.

[0007_exact_targets](../backend/migrations/versions/0007_exact_targets.py) projects the asserted issuer, order number and optional line from stored evidence. Composite foreign keys check the same key against the original STATUS or ASN assertion and the observed order. A matched ASN target line must equal the asserted line and exist on the target order. Required key checks prevent nulls from bypassing the foreign keys. Supplier, plant and part comparisons remain in the domain rules.

For a match, `observed_order_id` is the established target. For a conflict it comes from the separate `conflict_order_id`, including when the requested line is absent. Pending and unmatched decisions have neither. The current and history APIs follow the observed order to its creating submission and artifact. Legacy conflicts without stored identity retain null provenance in history. Backfill appends a new evaluation without changing the prior evidence.

The writer appends a row on change, recording system actor, decision time and rule version. current_matching_decisions selects the greatest decision ID per typed source. Count established relationships there with outcome = 'matched'. History includes superseded decisions. An unchanged evaluation adds nothing. Downgrade refuses populated decision history. Matching establishes Silver relationships only.

## Relationships and evidence

A trip persists across individual status events. A single status message can cite several orders. These references can all be valid simultaneously. Keep shipment references, ASN identity, delivery numbers and delivery note references distinct. T3 confirmation is supplementary.

A trip can group multiple orders, ASNs and status events. P0 permits one established trip per grouped record. A missing group leaves a standalone record. An order can have many confirmations and despatch lines. Each despatch line can reference at most one order line in P0. Defer split allocation across multiple order lines. Never infer all pairwise order-to-ASN links from trip membership.

MatchCandidate records a possible edge, evidence, conflicts, score and rule version. RecordLink records an established typed edge between immutable record versions with decision provenance. Supersede obsolete links and reconsider dependent results. Aggregate each eligible advice line once by material and compatible unit. Keep planned, promised, despatched and received quantities distinct. Report unknown unit conversions as findings.

### Digital Transport File

Each canonical trip includes its ordered STATUS events, including events with no assertions. Only consistent current matched decisions establish edges. Multiple event references to one order preserve separate evidence and count once for ownership. Two or more distinct trips exclude that order everywhere (`multiple_trips`). Unresolved STATUS assertions remain findings on their own trip.

An ASN enters consideration when at least one scoped assertion points to an order claimed by this trip, including disputed orders. This scope permits reporting missing or conflicting decisions. A shared party or unscoped number alone provides no connection. Every line must have a current established target uniquely owned by this trip. A missing decision, unresolved line, ungrouped order, different trip or disputed target excludes the entire advice. Otherwise valid lines on an excluded advice receive `incomplete_asn`. Findings retain the direct outcome separately from the membership reason.

Each evidence or finding row identifies the canonical event and position or ASN and line, creating submission and artifact, decision ID and rule version when present, and observed order and creator IDs when available. An observed order in a finding grants no membership. Coverage counts distinct grouped orders reached by accepted advices. Structural completeness requires an event, a grouped order, coverage of every grouped order and zero unresolved findings, including blocking conflicts. Validation state, reconciliation and Gold eligibility are independent.

## Silver quantity reconciliation

Order scope includes each canonical (ASN ID, ASN line number) with a verified current match to the requested order line. A sibling line can fail independently. Trip scope takes the same lines only through established DiTA advice membership. Disputed orders, incomplete advices and multi-trip advices contribute nothing to that trip. Replays, rejected revisions and invalid attempts create no additional canonical lines. Superseded decisions are outside the current view.

Group by order ID, order line number, material part number and unit. PostgreSQL sums NUMERIC directly and emits quantities as decimal strings before JSON encoding. The per-line input bound does not cap sums. Each group and the full result count distinct ASN headers and contributing lines. One header can span groups, so group header counts need not add to the overall count. Contribution rows retain both line identities, part, unit, quantity, decision ID, rule version and creating ASN submission and artifact IDs.

`order_line_count` covers the requested order or all uniquely grouped trip orders. `covered_order_line_count` counts lines with at least one eligible group. Zero counts measure evidence availability. Missing quantities remain unknown. No group is fabricated for an uncovered line. The comparison fields `planned`, `promised` and `received` are null and `outcome` is `insufficient_evidence`. Multiple advices indicate reported despatches. Neither receipt, shortage nor fulfilment follows from their number or from STATUS.

| Finding code | Meaning |
|---|---|
| missing_comparison_evidence | The response lacks plan, promise and receipt observations |
| missing_despatch_evidence | An order line has no eligible despatch, or the trip has no established order lines |
| unit_conversion_unavailable | A line has both KG and PCE, retained separately without conversion |
| excluded_contribution | A relevant ASN line failed verification or trip membership. See reason and source identity |
| excluded_status_reference | A trip reference failed DiTA membership. See event ID, position and reason |

Order diagnostics use scoped assertions or observed order IDs. Trip diagnostics follow DiTA scope. An assertion with no connection to the requested resource cannot be attributed by similarity. Findings identify current exclusions. Submission diagnostics and historical decisions remain available separately.

## Published despatch facts

[Revision 0008](../backend/migrations/versions/0008_publication.py) adds two Gold tables. Each `published_despatch_facts.id` identifies one version. A composite foreign key binds the decision ID, ASN line key, target order line key and matching rule version. Both canonical line keys are also foreign keys. A partial unique index permits one row with null `superseded_at` per ASN line. Versions retain the part, NUMERIC quantity, original unit, policy version, creator submission and artifact IDs on both sides, system actor and publication timestamp. The zero-based ASN position refers to the creating message. T1 stores line identity without a source offset. Follow the creating submission for normalization changes and any batch item link.

Each `publication_audit` entry references one version and records event type, reason, system actor and transition time. Each version has one published event and at most one superseded event. Unchanged and excluded evaluations do not produce transition events. History includes open but currently ineligible versions. Downgrade refuses populated history.

Eligibility uses [publication.v1](adr/016-despatch-publication.md). The exclusion count covers lines whose scoped assertion or current observation points to the order and fails eligibility. An unscoped assertion with no such connection cannot be attributed to an order. Each qualifying line counts once, independent of replays. Counts describe the run and supersession can overlap replacement or exclusion.

Current totals group eligible stored versions by order line, part and original unit. Sum NUMERIC before pagination and serialize decimal strings. The per-line bound never caps a sum. There is no zero fallback for an absent group. Planned, promised and received quantities are null. No conversion, trip assignment, physical delivery or complete fulfilment follows from publication.

## Operational records

The first schema enforces uniqueness of canonical orders by (issuer, order number) and logical messages by (source, type, message ID). Keep submission attempts, invalid parsed inputs and conflicting revisions separately so they do not consume canonical identity.

Submission points to a source artifact and processing attempts. A run owns unit outcomes and diagnostics. Keep raw artifact identity distinct from message and business event identity. A proposal references target version and source evidence. Review decisions, publication versions and audit entries retain their own IDs. See [architecture](ARCHITECTURE.md) for transitions and transaction boundaries.

### Implemented T1 persistence

Call submit_t1(database_engine(), raw_bytes) in the backend environment. Reject inputs above 256 KiB before acceptance. Transaction A commits the SHA-256 deduplicated bytea source_artifacts row and a fresh pending submissions row. No raw decoded payload goes into JSONB. Transaction B stores structured issues and validated change evidence with the outcome, logical_messages mapping, transport_orders and transport_order_lines as applicable.

At PostgreSQL READ COMMITTED isolation, a transaction-scoped advisory lock per issuer serializes identity decisions. Unique constraints protect both keys and per-order line numbers. Compare normalized source, order number, supplier, plant, date and the exact line-number to part-number mapping. Ignore encoding, field and line ordering and envelope message ID. A new message ID with identical facts records another mapping to the same order. Reused message IDs with different facts take conflict precedence over order conflicts.

Conflicts preserve new bytes, issue code and changes on the submission without changing the existing mapping. Invalid and conflicting attempts reserve no new identities. Only successfully mapped messages establish comparison baselines. No revision authority or conflict resolution is implemented. A failed second transaction leaves raw evidence and attempts a separate failure update. An outage or crash can leave a pending attempt. Manual resubmission creates a new attempt and rechecks committed effects.

### T1 batch lineage

[Migration 0002_batches](../backend/migrations/versions/0002_batches.py) expands shared binary artifact storage to 10 MiB. SHA-256 deduplication still covers all bytes. Each batch_imports row references one artifact and records receipt, status, completion, file issues and a nullable item count. Invalid structure has no reliable count. A valid array over 1,000 reports its detected length with no item rows.

[Migration 0009](../backend/migrations/versions/0009_batch_format.py) adds the required pair `format` and `adapter_version` to batch_imports. Existing batches retain their IDs, artifacts, links and outcomes and receive `json` with `t1.json.v1`. CSV batches use `csv` with `t1.csv.v1`. Downgrade refuses existing CSV history. Database guards protect CSV parent identity and prevent removing or reassigning its item links. Losing a link would make a derived submission indistinguishable from standalone JSON.

The batch_items primary key is (batch_id, position). Position is the zero-based JSON array index or logical CSV data record index excluding the header. Embedded line endings do not advance it. Each row has either a unique submission reference or a located oversized-item issue. No child status is copied. Submission reads expose nullable batch_id, batch_position and batch_artifact_id. Retrieve the original bytes through the parent artifact, including BOM, quoting and line endings.

JSON children retain exact element slices. The [flat CSV contract](../README.md#synthetic-flat-t1-csv) derives compact UTF-8 JSON with no trailing newline, unescaped non-ASCII text and key order source, message_id, type, order_number, supplier_code, plant_code, dispatch_date, lines. Type is T1. Empty line_number and part_number yield zero lines, otherwise one line carries these keys in that order. The derived artifact can share stored bytes with an identical JSON submission. The submission link determines provenance. Gold checks replayed bytes against that specific creating submission before trusting a CSV-derived target.

Counts group linked submissions by status, include standalone oversize errors under validation_error and subtract attempted positions from a known total for unattempted. Unknown totals have zero reported attempts and no inferred positions. A pending submission has committed acceptance but no final outcome. The items endpoint only lists recorded positions.

## Candidate evaluation projections

[ADR-017](adr/017-candidate-ranking.md) defines immutable Silver headers in `candidate_evaluations` and ordered evidence rows in `match_candidates`. The API serializes every bigint identity as a decimal string, including decision, conflict, creator submission and artifact IDs in nested snapshots. Keep business identifiers such as line numbers verbatim. Source snapshots use the `kind` discriminator for ASN lines and STATUS reference positions. Evidence records the observed values, classification, points and reason per feature.

The current endpoint discriminates `current` and `unavailable` by `state`. Historical detail and summary rows always carry `historical`, even when the stored evaluation is also current. Availability is independent of the evaluation outcome. Overflow stores a lower bound of 101 and no candidates. Equal semantic ranks preserve ambiguity regardless of display position. Every response envelope and summary carries `advisory_only=true` and `established=false`.

## Bronze dashboard projections

Each row of `submissions` contributes exactly one attempt, including each accepted batch child. Batch containers and rejected items lacking a submission contribute none. Reuse of an artifact, logical message or canonical identity never merges attempts.

| Current submission status | Counting scope |
|---|---|
| `created` | Attempts that created a canonical record |
| `duplicate` | Replays with reused business effects |
| `conflict` | Attempts with conflicting business or message evidence |
| `parse_error` | Attempts rejected during parsing |
| `validation_error` | Attempts rejected during validation |
| `pending` | Recorded attempts without a persisted terminal outcome |
| `failed` | Attempts with a recorded technical failure |

The seven disjoint counts sum to `total`. An interrupted attempt can remain pending if failure recording could not complete. These statuses are independent of matching, reconciliation and publication. Activity groups by `submissions.created_at` using UTC half-open intervals. Completion can change a past bucket's outcome distribution. Outcome-transition history cannot be reconstructed.

`ingestion_type` records the requested route and can be null on legacy attempts. Only a linked logical message supplies `source`, `message_type`, business `message_id` and canonical references. Missing values remain null. The submission artifact ID and SHA-256 describe the submitted message bytes. A batch child also exposes its batch ID, zero-based position, parent artifact ID, format and adapter version. For CSV, the child digest covers derived JSON and the parent identifies the original CSV bytes. No stored source evidence is synthesized.

## Dashboard evidence counts

All populations refer to one read snapshot. The dashboard adds no stored state.

| Field | Counting unit and inclusion rule |
|---|---|
| `silver.verified_status_references` | One canonical STATUS event and reference position passing the shared current exact verification |
| `silver.verified_asn_lines` | One canonical advice and line number passing the same verification against its order line |
| `silver.verified_relationships` | Sum of those two disjoint assertion populations, including separate references to the same target |
| `silver.unresolved_references` | All remaining assertions, including missing decisions, pending, unmatched, conflicting and inconsistent evidence |
| `silver.current_candidate_evaluations` | At most one latest rank.v1 evaluation per current unresolved exact decision, with available inputs and matching fingerprint. Includes blocked, insufficient, empty and overflow outcomes |
| `silver.ambiguous_candidate_evaluations` | Current evaluations whose outcome is ambiguous because first place is tied |
| `gold.current_trusted_facts` | Open publication versions passing the full current publication.v1 read policy |
| `gold.stale_open_versions` | Remaining open versions, including any that lost trust after a decision or provenance change |
| `gold.superseded_versions` | All versions with a supersession timestamp, regardless of present eligibility |
| `exceptions.orders_missing_despatch_evidence` | Distinct canonical orders with no lines or at least one uncovered order line under order-level reconciliation |
| `exceptions.cross_trip_conflict_orders` | Distinct orders with verified STATUS associations to more than one distinct trip globally |

Verified and unresolved counts partition all canonical assertions. Advisory results never authorize relationships. The three Gold categories partition all stored versions. Unpublished Silver observations contribute no Gold facts.

Exceptions also reuse the Silver unresolved and ambiguous counts. A tied evaluation can concern an unresolved assertion on an order with missing evidence. These counts cannot determine the number of unique affected business objects.

Order coverage uses eligible ASN contributions independently of trip grouping. Multiple advices and incompatible units can still cover a line. Count an affected order once across all lines and never count it again through trip reconciliation. The broader comparison outcome always lacks planned, promised or received observations under the current contract. No differentiated comparison-gap count is claimed. Missing despatch evidence conveys neither a quantity of zero nor a mismatch, shortage, receipt or fulfilment conclusion.
