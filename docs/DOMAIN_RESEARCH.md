# Automotive inbound transport research

## Public evidence

The public recommendation summaries establish message purposes. The project uses the part labels and milestone priorities supplied by the Lead Engineer.

| Public reference | Meaning used here | Scope |
|---|---|---|
| [VDA 4933 Parts 1 and 3](https://www.vda.de/en/news/publications/publication/vda-4933---part-1-and-3-standardized-transport-order-and-order-confirmation--materials--v3p1-2023-06) | Transport instruction (T1) and confirmation (T3) | T1 P0, T3 P1 |
| [VDA 4945](https://www.vda.de/en/news/publications/publication/vda-4945---transport-status-report-with-edi-v-3.2-2026-10) | Status reports about events along a transport chain | P0 |
| [VDA 4987](https://www.vda.de/en/news/publications/publication/vda-4987---despatch-advice-with-edi-v3.2-2026-10--replaces-vda-4913-) | Despatch advice (ASN) using DESADV in the recommendation | P0 |

A transport order instructs transport. A purchase order concerns procurement. A status event alone does not establish receipt of a particular quantity.

## Field provenance

The Lead Engineer supplied the matching field inventory from the hackathon review. The presentation-derived project interpretation uses VDA 4945 events as trip-level evidence. One message may cite several transport orders. T3 is supplementary. These are project assumptions. **All field-level mappings below are unverified** against the presentation and individual VDA segments. The presentation was unavailable for independent review. No confidential source material is reproduced. Proposed locations and names are synthetic. They imply no mandatory VDA fields, qualifiers or compliance.

| Supplied concept | Proposed JSON key | Synthetic use |
|---|---|---|
| Transport order number | order_number | T1 identity, optional reference on ASN and T3, repeated in status order_references |
| ASN identity (synthetic) | advice_number | Supplier-scoped despatch advice identifier |
| Shipment number | shipment_number | Optional status and ASN evidence |
| Delivery note number | delivery_note_number | Optional ASN reference |
| Supplier DUNS | supplier_duns | Optional fictional supplier alias on T1, ASN and status |
| Supplier code | supplier_code | T1 and ASN supplier identity within issuer scope |
| Plant code | plant_code | T1 and ASN destination evidence, optional on status |
| Part numbers | part_number | T1 and ASN lines |
| Dispatch date | dispatch_date | Planned on T1, actual on ASN |
| Despatched quantities | quantity, unit | ASN lines only for despatched totals |
| Delivery number | delivery_number | Optional distinct ASN reference |

Do not merge shipment, ASN, delivery note and delivery numbers by spelling alone. Before adopting an external mapping, record its public edition, segment or authorized reference, qualifier, cardinality and scope. Until then use the [synthetic contracts](DATA_MODEL.md). JSON and CSV are project representations only.
