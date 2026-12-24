# Proposed conceptual data model

All contract details here are synthetic assumptions pending review. See [field provenance](DOMAIN_RESEARCH.md). Entities describe responsibilities before physical schema design.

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

Proposed first JSON keys are source, message_id, type (T1), order_number, supplier_code, plant_code and dispatch_date. Optional lines require line_number and part_number. Use ISO calendar dates and offset-aware event timestamps. Preserve event time separately from arrival time. Trim outer whitespace only for configured fields. Preserve punctuation and case unless a versioned source rule explicitly maps them.

## Relationships and evidence

A trip persists across individual status events. A single status message can cite several orders. These references can all be valid simultaneously. Keep shipment references, ASN identity, delivery numbers and delivery note references distinct. T3 confirmation is supplementary.

A trip can group multiple orders, ASNs and status events. P0 permits one established trip per grouped record. A missing group leaves a standalone record. An order can have many confirmations and despatch lines. Each despatch line can reference at most one order line in P0. Defer split allocation across multiple order lines. Never infer all pairwise order-to-ASN links from trip membership.

MatchCandidate records a possible edge, evidence, conflicts, score and rule version. RecordLink records an established typed edge between immutable record versions with decision provenance. Supersede obsolete links and reconsider dependent results. Aggregate each eligible advice line once by material and compatible unit. Keep planned, promised, despatched and received quantities distinct. Report unknown unit conversions as findings.

DigitalTransportFile is a derived trip view. Its completeness is independent of record validity. Without linked ASN evidence it remains incomplete, even with valid orders, status events and T3 confirmations. A candidate ASN does not qualify. Show linked records, ordered events, parties, totals, findings and lineage. Separate unresolved evidence in the analyst view. Trusted retrieval uses eligible published facts and links only.

## Operational records

The first schema enforces uniqueness of canonical orders by (issuer, order number) and logical messages by (source, type, message ID). Keep submission attempts, invalid parsed inputs and conflicting revisions separately so they do not consume canonical identity.

Submission points to a source artifact and processing attempts. A run owns unit outcomes and diagnostics. Keep raw artifact identity distinct from message and business event identity. A proposal references target version and source evidence. Review decisions, publication versions and audit entries retain their own IDs. See [architecture](ARCHITECTURE.md) for transitions and transaction boundaries.
