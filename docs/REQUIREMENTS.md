# Requirements and acceptance criteria

Proposed verifiable contracts for the [roadmap](ROADMAP.md). P0 unless marked P1. Each row defines one requirement and its observable acceptance test. Accepted principles remain in the [decision index](ARCHITECTURE.md).

| ID | Required behavior | Acceptance criterion |
|---|---|---|
| FR-ING-001 | Accept Transport Order JSON and preserve original bytes | Retrieve the accepted artifact byte-for-byte with source, receipt time and SHA-256 even after parsing failure |
| FR-ING-002 | Support bounded JSON batches and CSV | Equivalent inputs yield equal canonical facts. A structurally broken file yields a file error without invented rows |
| FR-NRM-001 | Apply versioned source rules | An authorized alias resolves consistently on repeat normalization. An unknown alias remains distinct |
| FR-VAL-001 | Separate syntax and business validation | Missing required field yields a located blocking issue in Silver without creating a valid canonical object. Unparseable input yields a Bronze-linked error |
| FR-IDM-001 | Distinguish submissions, events and revisions | The first schema rejects concurrent duplicate scoped business keys. Repeating bytes or re-encoding an event adds no business effect. Changed facts under the same key raise a conflict and preserve both versions |
| FR-MAT-001 | Resolve consistent scoped references | Each compatible scoped reference in a multi-order status links once. Missing target remains pending and resolves on arrival. Contradictions never auto-link |
| FR-MAT-002 | Rank candidates with evidence | Store reasons and rule version. Ties stay ambiguous and unsupported candidates never become established links |
| FR-REC-001 | Reconcile eligible quantities | Two distinct despatches of 3 and 5 plus a replay of 3 total 8 in the same unit. Promises and receipts remain separate |
| FR-DTF-001 | Derive a trip view | A trip with two orders and two ASNs lists each established record once with provenance. Candidates are excluded from trusted links. Without linked ASN evidence the file remains incomplete regardless of individual record validity |
| FR-PUB-001 | Apply fact-level trust rules | Blocking errors and missing required links block dependent facts. Permitted warnings and unrelated proposals leave eligible facts publishable |
| FR-LIN-001 | Preserve transformation and decision history | Trace each published version to input locations, processing runs and decision evidence after reprocessing |
| FR-API-001 | Return a processed record by ID | REST retrieval returns canonical values, validation state, issues and lineage references. Unknown ID returns 404 |
| FR-SYN-001 | Generate reproducible synthetic inputs | Each profile reproduces identical bytes and labels for a fixed seed, versions and configuration |
| FR-EVAL-001 | Compare matching methods independently | Same held-out inputs produce separate baseline and candidate reports with counts, rates and error categories |
| FR-ING-003 | P1 ingest confirmations and synthetic emails | T3 references a transport order. An email remains evidence without changing dispatched totals |
| FR-AI-001 | P1 isolate and review proposals | Reject invalid output. Pending, rejected and stale proposals cannot publish. Current approval still requires revalidation |
| FR-AI-002 | P1 expose review and evaluate AI separately | Dashboard shows evidence and decision history. Disabling AI preserves deterministic results. Report AI changes separately |
| NFR-REL-001 | Preserve atomicity and safe recovery | Fail a required child write and retain only raw evidence, diagnostics and independent successful units. Fail publication audit and observe no publication |
| NFR-SEC-001 | Restrict input, deployment and label access | Reject unsupported or oversized uploads before acceptance. Processing cannot read labels. Shared access requires authenticated, authorized actors |
| NFR-PERF-001 | Bound synchronous work | Exercise each limit below at and above its boundary. Report throughput and latency by profile without assumed performance |
| NFR-REP-001 | Reproduce evaluation | Manifest identifies versions, seeds, split and checksums. Independent rerun reproduces deterministic link sets |
| NFR-MNT-001 | Keep business rules independent | Run domain tests without HTTP, database or provider access |

## Proposed limits

| Resource | Inclusive maximum |
|---|---|
| Uploaded artifact | 10 MiB |
| Structured messages or CSV data rows per artifact | 1,000 |
| Individual JSON message | 256 KiB |
| JSON container depth, root counts as one | 20 |
| CSV columns | 100 |
| Ordinary text field | 4,096 characters |
| Detail lines per message | 500 |
| Active import jobs | 1 |
| Retrieval page | 200 records, default 50 |
| P1 email body | 64 KiB |

UTF-8 only. All applicable limits must hold. Reject unsupported formats and excessive artifact sizes before acceptance. After acceptance preserve bytes and report the violated limit at the narrowest safely identifiable scope. Reject a second concurrent import as busy. Reject excessive page sizes. These limits are proposals, not measured capacity.
