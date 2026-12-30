# LogiFlow

LogiFlow is an independent learning and portfolio project for traceable business data processing. Its first use case links automotive inbound transport messages into a Digital Transport File.

**Current state** — Synthetic [T1](backend/t1.py), [STATUS](backend/status.py) and [ASN](backend/asn.py) processing, [PostgreSQL submission](backend/persistence.py) and the [local REST API](backend/api.py) are available. Exact scoped matching, the derived Digital Transport File and Silver quantity reconciliation are available. Explicit Gold publication supports verified ASN despatch lines with audit history. The [frontend](frontend/README.md) uses synthetic fixtures. Bronze dashboard reads are available separately. Live integration and AI-assisted publication remain planned.

## Generate a synthetic dataset

From the repository root with Python 3.12 and uv, choose a fresh dataset ID. Generation uses only the standard library and runs without PostgreSQL.

```sh
cd backend
uv run --locked python -m synthetic ../data/configs/tiny-development.json run01
uv run --locked python -m synthetic ../data/configs/demo-development.json run02
uv run --locked pytest -q tests/test_synthetic.py
```

[Configurations](data/configs/) cover Tiny (30 instances) and Demo (300) for development and held-out splits. Rerun the same configuration with another ID to reproduce identical files. Existing destinations are refused. Only give processing the contents of `data/generated/run01/`. Follow `arrival.json` in order and POST each file unchanged to its indicated route as application/json. Keep `data/private/` and `data/ground_truth/` separate.

All distributions are synthetic experimental choices. They do not represent measured VW distributions. See the [scenario and fault contract](docs/SYNTHETIC_DATA_SPEC.md) before using held-out data.

## Evaluate exact.v1 on development inputs

Generate the two development datasets above and start the isolated PostgreSQL 16 test service as described below. From `backend/`, run the processor twice for Tiny and once for Demo. Each invocation prints a fresh run ID and retained schema name.

```sh
uv run --locked --env-file ../.env python -m evaluation.runner run01
uv run --locked --env-file ../.env python -m evaluation.runner run01
uv run --locked --env-file ../.env python -m evaluation.runner run02
```

Set `tiny_a`, `tiny_b` and `demo` to those run IDs in order. Compare deterministic predictions and invoke the independent scorer only after freezing the runs.

```sh
cmp "../benchmarks/results/$tiny_a/predictions.json" "../benchmarks/results/$tiny_b/predictions.json"
uv run --locked python -m evaluation.scorer "$tiny_a"
uv run --locked python -m evaluation.scorer "$tiny_b"
uv run --locked python -m evaluation.scorer "$demo"
```

Each ignored `benchmarks/results/<run-id>/` contains an input-only read-only copy, deterministic `predictions.json`, separate `timing.json`, a `frozen.json` completion record and, after scoring, `report.json`. The scorer checks the frozen files and original development delivery against private checksums. Existing reports cannot be overwritten. Test schemas and files accumulate by design.

The two Tiny runs produced byte-identical predictions. Demo recovered 90 of 200 clean links and all 90 observable positives with zero false positives. See the [evaluation protocol and measured results](docs/TEST_STRATEGY.md#development-baseline) for denominators and limitations. These are synthetic development measurements.

### Optional advisory export

For an approved development experiment, select a development delivery explicitly. From `backend/` use a fresh run and its printed run ID.

```sh
uv run --locked --env-file ../.env python -m evaluation.runner "$dataset" --candidates
uv run --locked python -m evaluation.scorer "$run_id"
uv run --locked python -m evaluation.candidate_scorer "$run_id"
```

The optional phase uses the same isolated PostgreSQL 16 schema after the last arrival. It adds frozen `candidate_predictions.json` and `candidate_timing.json`. The offline candidate scorer writes `candidate_report.json` independently of baseline accuracy. Compare prediction bytes across repetitions and keep timing separate. A baseline-only run cannot be scored for candidates. See [candidate metrics](docs/TEST_STRATEGY.md#candidate-retrieval-evaluation) for label populations and tie handling. For the five-run protocol, run Tiny once without and twice with `--candidates`, then Demo once without and once with it. Freeze and compare all files before invoking either scorer. Score all five baselines and the three candidate exports.

Before freezing, the runner requires exactly one evaluation per unresolved final exact decision. Before opening labels, the candidate scorer rejects evaluations attached to matched decisions. Check the report's `inventory` for missing evaluations and orphan sources. Neither earns retrieval credit.

[Task 016.5](docs/TEST_STRATEGY.md#development-comparison) reproduced the earlier exact predictions byte for byte. On Demo, `rank.v1` retrieved all 50 primary targets, but 40 shared first place with an equally supported alternative. Guaranteed Recall@1 was 10/50 and guaranteed Recall@3 was 50/50. Including 10 blocked contradictions gave 50/60 guaranteed at K=3. None of the 40 genuine negatives received a proposal. These advisory results confer no automatic matching credit. Held-out comparison remains pending.

## Local development

Use Python 3.12, uv and Docker Compose. From the repository root, copy .env.example to .env if absent and set distinct local passwords. Keep .env private. Compose reads it automatically. Pass it to uv for Python commands.

```sh
docker compose up -d --wait db
cd backend
uv run --locked --env-file ../.env alembic upgrade head
uv run --locked pytest tests/test_t1.py -q
```

For the complete suite start the separate, ephemeral PostgreSQL 16 test service from the repository root.

```sh
docker compose up -d --wait db-test
(cd backend && uv run --locked --env-file ../.env pytest -q)
docker compose stop db-test
```

Integration tests skip without TEST_DB_PASSWORD. Each test migrates a fresh schema in logiflow_test and drops only that schema. The test service loses its data on stop. Development uses a named volume. Both ports bind only to IPv4 loopback. Change the configured ports before starting if necessary.

See the [input contract](docs/DATA_MODEL.md) and [manual cases](data/fixtures/t1/expected.json).

## Bronze dashboard API

These read-only endpoints use persisted attempts. The current frontend still uses its own synthetic fixtures.

| GET path | Result |
|---|---|
| `/api/v1/dashboard/bronze?reference_date=2026-03-29` | All-time `totals`, UTC reference date and `activity.days` and `activity.weeks` in chronological order |
| `/api/v1/dashboard/submissions?ingestion_type=T1&outcome=duplicate&limit=50&offset=0` | Filtered `total`, `limit`, `offset` and `items` ordered by creation time then submission ID, both descending |
| `/api/v1/dashboard/submissions/{id}` | One attempt with persisted diagnostics, artifact digest, message and batch lineage |

The optional `reference_date` defaults to today in UTC. Supply a valid calendar date in exactly `YYYY-MM-DD` format from `0001-01-28` through `9999-12-30` so both window boundaries fit. Numeric timestamps and datetime strings return 422. It selects the final included day of the activity window only. For March 29, the four rolling weeks cover March 2 through March 29. The seven days cover March 23 through March 29. Every bucket starts at midnight UTC on `start_date` and excludes midnight on `end_date_exclusive`. Empty buckets contain zero counts. Outcomes are current even for earlier creation dates. See [counting rules](docs/DATA_MODEL.md#bronze-dashboard-projections).

List filters combine with AND. Use `submission_id` for an exact positive decimal bigint, `source` for a literal case-insensitive substring (1–128 characters, including literal percent and underscore), `ingestion_type` for T1, STATUS, ASN or `unknown`, and `outcome` for any persisted status. Use URL encoding for special characters. The default limit is 50, maximum 200. Dashboard list `offset` is a decimal string from `0` (default) through `9223372036854775807`. Use ASCII digits without signs, whitespace or leading zeros. Preserve the string when passing it to a generated client. An offset beyond the matching rows returns an empty page with the full filtered total.

Database IDs, counts and response offsets are decimal strings. Page limits and zero-based batch positions are small integers. Keep business identifiers as supplied, including leading zeros. Timestamps use UTC. Invalid query parameters return 422, missing or invalid detail IDs return 404 and database failures return a sanitized 503. Each request has its own snapshot. The existing `/api/v1/submissions/{id}` contract is unchanged.

## Silver and Gold dashboard API

`GET /api/v1/dashboard/evidence` returns three sections in one read-only snapshot. Counts are decimal strings, including `"0"` for empty populations. The endpoint has no display limits or mutation side effects.

- `silver` counts verified STATUS reference positions and ASN lines, unresolved assertions and current advisory evaluations. Ambiguous evaluations are a subset of current evaluations.
- `gold` separates current trusted despatch facts, stale open versions and superseded versions. A stored open version can lose trust before publication is refreshed.
- `exceptions` repeats unresolved references and ambiguous evaluations and reports orders missing despatch evidence and orders disputed across trips. Categories overlap and use different units. There is no combined total.

See [metric definitions](docs/DATA_MODEL.md#dashboard-evidence-counts) and [verification costs](docs/ARCHITECTURE.md#evidence-dashboard-reads). This request rechecks fingerprints and original evidence synchronously. Separate requests, including Bronze, can observe different commits. The frontend still uses illustrative fixtures and makes no live requests.

## Local T1 API

After starting the development database and applying migrations, run from `backend/` with synthetic data only. Keep the service on loopback. It has no authentication or authorization.

```sh
uv run --locked --env-file ../.env uvicorn api:create_app --factory --host 127.0.0.1 --port 8000
```

Open [Swagger UI](http://127.0.0.1:8000/docs). From a second terminal at the repository root, submit a fixture and follow the returned Location. Replace the example IDs with the submission ID from Location and the separate order_id and artifact_id from the submission.

```sh
api=http://127.0.0.1:8000/api/v1
curl -i -H 'Content-Type: application/json' --data-binary @data/fixtures/t1/inputs/valid.json "$api/submissions/t1"
curl "$api/submissions/1"
curl "$api/transport-orders/1"
curl "$api/artifacts/1" --output /tmp/logiflow-t1.bin
cmp data/fixtures/t1/inputs/valid.json /tmp/logiflow-t1.bin
```

POST accepts one application/json message through 256 KiB inclusive, with absent or identity Content-Encoding. The parser expects UTF-8. Every completed attempt returns **201 Created**, a Location for the new submission and a JSON receipt with id and status.

| Status | Meaning |
|---|---|
| created | A new canonical order was stored |
| duplicate | Existing business effects were reused |
| conflict | Facts or identity disagree with an existing record. The original order remains unchanged |
| parse_error | Bytes were preserved but decoding or parsing failed |
| validation_error | Parsed data failed T1 checks |

GET returns 200 with submission evidence, canonical order JSON or unchanged application/octet-stream bytes. Submission reads may also show pending or failed after interrupted processing. Missing logical links are null. Retrieval does not establish Gold eligibility.

Errors carry a JSON code. Unknown or invalid IDs return 404 (not_found). POST rejects oversized bodies with 413 (message_too_large) and unsupported headers with 415 (unsupported_media_type or unsupported_content_encoding) before storage. A database error returns 503 (database_unavailable). Evidence may already have committed. Resubmission records another attempt and retains the existing identity checks.

## Gold despatch publication

Apply Alembic head and run the [matching backfill](#exact-matching) before serving reads. Migration `0008_publication` starts with empty Gold history. It adds a unique decision index, so schedule the upgrade with time for the index build. Use the local API and replace the example order ID and publication ID independently.

```sh
curl -X POST "$api/transport-orders/1/publication"
curl "$api/transport-orders/1/published-facts?facts_limit=20&totals_offset=0"
curl "$api/published-facts/1/history?versions_limit=10&events_limit=20"
```

POST takes no input body. The system evaluates all relevant lines and returns counts for `published`, `unchanged`, `superseded` and `excluded`. A replacement counts once in each transition. Repeating an unchanged run adds no facts or events. Client input cannot set the actor. Ingestion and reads never publish.

The order GET returns current stored facts and published-only totals. Use a fact's `id` to retrieve its ASN line history, including retired versions. Each collection accepts its own `_limit` (1–200, default 50) and `_offset` (nonnegative signed bigint, default 0). Each page reports its full total. Facts, versions and events sort by increasing ID. Totals sort by order line, part and unit. Unknown IDs return 404, invalid bounds 422 and database failures a sanitized 503.

A stale fact disappears immediately from current reads. Run POST again to record supersession and publish any eligible replacement. Empty totals mean unknown despatch when the total group count is zero. Exact decimal strings retain each original unit. These synthetic facts make no trip, receipt or fulfilment claim. See [ADR-016](docs/adr/016-despatch-publication.md) for policy and operational limits.

## Silver quantity reconciliation

After [matching setup](#exact-matching), use canonical order or trip IDs.

```sh
curl "$api/transport-orders/1/reconciliation?groups_limit=20&contributions_offset=0"
curl "$api/transport-trips/1/reconciliation?findings_limit=10"
```

Both GET routes return independently paged `groups`, `contributions` and `findings`. Append `_limit` (1–200, default 50) or `_offset` (nonnegative signed bigint, default 0) to each name. Each page exposes `items`, `total`, `limit` and `offset`. Unknown IDs return 404 and invalid bounds return 422. Counts and grouped sums use all eligible lines in the response snapshot.

A verified ASN line counts for its order. It counts for a trip only when DiTA accepts the whole advice. Two distinct despatches of 3 and 5 PCE plus a replay of the first give `reported_despatched` of `"8"` for the same order, line, part and unit. KG stays separate. Empty groups mean unknown despatch when the total group count is zero. Planned, promised and received quantities are null. Comparisons return `insufficient_evidence` even after an ARRIVED event. See [quantity semantics](docs/DATA_MODEL.md#silver-quantity-reconciliation).

## Digital Transport File (DiTA)

After [matching setup](#exact-matching), use the internal trip ID from a STATUS event.

```sh
curl "$api/transport-trips/1/digital-transport-file?orders_limit=20&asns_offset=0"
```

This read-only Silver view returns the trip ID, source, trip reference, `complete`, `covered_orders` and five independent pages. Each of `events`, `orders`, `asns`, `evidence` and `unresolved` accepts its own `_limit` (1–200, default 50) and `_offset` (nonnegative signed bigint, default 0). Each page contains `items`, `total`, `limit` and `offset`. Unknown trips return 404 and invalid bounds return 422. Events sort by time then ID, orders and ASNs by ID, and links by event ID and position followed by ASN ID and line number. Empty pages retain whole-trip totals. New evidence can shift pages between requests.

Check each order's `covered` flag and the unresolved page when the file is incomplete. A matched line can still belong to an excluded advice. See the [membership rules](docs/DATA_MODEL.md#digital-transport-file). Completeness provides no quantity or publication guarantees.

## Exact matching

New canonical STATUS references and ASN lines are evaluated automatically. A late T1 can resolve pending references. For existing data, run these commands from `backend/` before using matching reads.

```sh
uv run --locked --env-file ../.env alembic upgrade head
uv run --locked --env-file ../.env python -m matching_store
```

The second command prints the number of decisions added. It is safe to repeat and holds the matching write lock for its whole transaction. Schedule it during a quiet period. Run both steps before serving reads. Revision 0007 preserves historical decisions. Backfill appends corrections for inconsistent targets and records missing conflict provenance on a new decision.

```sh
curl "$api/matching-decisions?status_event_id=1&limit=50&offset=0"
curl "$api/matching-decisions?asn_id=1"
curl "$api/matching-decisions/1/history"
```

Use either source filter or omit both for all current decisions. Replace the history ID with any decision ID for the desired reference. Both GET routes return arrays ordered by increasing decision ID, including unresolved outcomes. Default limit is 50 (1–200), offset starts at 0. An empty page returns []. Invalid bounds return 422, combined filters return 400 and unknown history IDs return 404. Concurrent decisions can shift offsets. Only current matched rows establish links. Both endpoints include nullable `observed_order_id`, `observed_submission_id` and `observed_artifact_id`. These identify the evaluated order and its creating evidence even for conflicts. Target fields stay null on conflicts, pending and unmatched decisions. See the [baseline policy](docs/DATA_MODEL.md#exact-matching-policy).

## Local STATUS API

Apply Alembic head (0009_batch_format) before starting the API. Use the same server, request limits, receipt and error conventions as T1. From the repository root, use the api variable above and replace each example ID with the corresponding response value.

```sh
curl -i -H 'Content-Type: application/json' --data-binary @data/fixtures/status/inputs/many.json "$api/submissions/status"
curl "$api/submissions/1"
curl "$api/transport-status-events/1"
curl "$api/transport-trips/1?limit=50&offset=0"
```

Submission details expose ingestion_type (T1, STATUS or ASN) even when parsing fails. Historical attempts without reliable evidence return null. The separate message_type comes only from a linked logical message and otherwise remains null.

Follow Location to the submission, then status_event_id to the event and trip_id to the trip. The IDs in these URLs are database keys. Trip responses include limit (default 50, range 1–200), offset (default 0, nonnegative), total event count and the events page. Events are ordered by event time then internal ID, with original submission and artifact IDs. An offset past the last event yields an empty page. Invalid bounds return 422. The event retains its original references. Read matching decisions separately. The [synthetic STATUS contract](docs/DATA_MODEL.md#implemented-synthetic-status-contract) draws inspiration from the purpose of VDA 4945. Its JSON and codes are project-specific.

## Local ASN API

After upgrading to `0009_batch_format`, submit one [synthetic despatch advice](docs/DATA_MODEL.md#implemented-synthetic-asn-contract) using the T1 content headers, 256 KiB limit and receipt conventions.

```sh
curl -i -H 'Content-Type: application/json' --data-binary @data/fixtures/asn/inputs/many.json "$api/submissions/asn"
curl "$api/submissions/1"
curl "$api/despatch-advices/1"
```

Replace the first example ID using Location and the second using the submission’s nullable `asn_id`. The advice returns exact decimal strings, original order assertions and the creating submission and artifact IDs. Replaying a submission leaves quantities unchanged. Only T1 supports batches.

## Synthetic flat T1 CSV

Upgrade to Alembic head (`0009_batch_format`). From the repository root, send [the sample CSV](data/fixtures/csv/orders.csv) to the local API.

```sh
curl -i -H 'Content-Type: text/csv; charset=utf-8' --data-binary @data/fixtures/csv/orders.csv "$api/batches/t1/csv"
```

The `t1.csv.v1` adapter requires this exact sequence of eight case-sensitive header values.

```csv
source,message_id,order_number,supplier_code,plant_code,dispatch_date,line_number,part_number
SYN-A,01,0007,003,001,2024-02-29,01,00-A
```

Use UTF-8 with an optional initial BOM. The charset may be omitted. Use commas, double quotes around quoted fields and doubled quotes for literal quotes. CRLF, LF and CR end records outside quotes. Quoted newlines are retained. The final line ending is optional. No space skipping, backslash escape, comments or type inference. Blank records, bare quotes in unquoted fields, malformed quotes and wrong column counts fail the file. A header alone is an empty batch.

Each logical record creates one T1 input with zero or one detail. Two empty detail fields produce an empty lines array. Otherwise both values go into one line, including an empty value for the validator to reject. No multi-row grouping or mixed message types. Identifiers retain leading zeros. Existing T1 normalization and validation apply after derivation.

The 10 MiB file limit includes the header and BOM. At most 1,000 data records are allowed. The general width ceiling is 100 columns and this contract requires exactly eight. Structure is checked before any child processing. Derived JSON over 256 KiB produces a located item rejection. Other invalid rows can coexist with successful orders. The sample yields three creations and two validation errors on a fresh database.

Use the same batch detail and item routes below. Batch `artifact_id` retrieves the original file. Each accepted child's submission `artifact_id` retrieves derived JSON. Follow `batch_id`, `batch_position` and `batch_artifact_id` on the submission back to the original logical data record. [Batch lineage](docs/DATA_MODEL.md#t1-batch-lineage) explains Gold replay.

## Bounded T1 batch API

Apply Alembic head before use. From the repository root, using the same api variable as above, replace 1 with the batch ID from Location.

```sh
curl -i -H 'Content-Type: application/json' --data-binary @data/fixtures/batches/inputs/mixed.json "$api/batches/t1"
curl "$api/batches/1"
curl "$api/batches/1/items?offset=0&limit=50"
```

The JSON route accepts a UTF-8 JSON array up to 10 MiB inclusive, 1,000 elements and 256 KiB per element. The entire envelope is checked before any child effects. A bad envelope or excess count records a file error. An oversized element records a validation error at its index and processing continues. Retrieve the exact array with GET /api/v1/artifacts/{artifact_id}.

Recorded expected outcomes return 201 with Location and the batch summary. Completed means every item was created or duplicated, including the empty case. Partial means successes and rejections. File errors, zero successes in a nonempty batch and known interruptions mean failed. GET items lists attempted positions in original order, default 50, maximum 200. Invalid pagination returns 422.

A competing batch returns 409 before acceptance. Oversized requests return 413 and unsupported media types or encodings return 415. Unknown IDs return 404. Database errors return 503. Check persisted outcomes before resubmitting. A crash can leave an unfinished attempt. Replay starts a new attempt with the existing business identity checks. See [ADR-015](docs/adr/015-bounded-t1-batches.md).

## Start here

- [Project specification](docs/PROJECT_SPEC.md) and [requirements](docs/REQUIREMENTS.md)
- [Domain research](docs/DOMAIN_RESEARCH.md) and [data model](docs/DATA_MODEL.md)
- [Architecture and decision index](docs/ARCHITECTURE.md)
- [Synthetic data](docs/SYNTHETIC_DATA_SPEC.md) and [test strategy](docs/TEST_STRATEGY.md)
- [Vertical slices](docs/ROADMAP.md) and [engineering guidelines](AGENTS.md)

Only synthetic business data is in scope. No manufacturer affiliation, production readiness or standards compliance is claimed.

## Advisory candidate evaluations

Use an unresolved matching decision ID. POST takes no body and evaluates the current canonical observations under `rank.v1`. Repeating it on unchanged inputs returns the same evaluation with HTTP 200.

```sh
api=http://127.0.0.1:8000/api/v1
path="$api/matching-decisions/1/candidate-evaluations"
curl -X POST "$path"
curl "$path/current"
curl "$path?limit=50&offset=0"
curl "$api/candidate-evaluations/1"
```

Use the returned evaluation ID for the last request. GET never refreshes. Branch on `state` before using results. A current evaluation may be ambiguous, blocked, empty or overflowing. An unavailable response has HTTP 200, a reason and a null evaluation. After a stale result, explicitly POST again. History lists historical summaries newest first across versions of the same assertion. Limit ranges from 1 to 200 and offset from 0 to 9223372036854775807. Detail always represents historical evidence.

Keep decimal ID strings intact in clients. Equal scores share a semantic rank. Display order breaks no ties. Scores are advisory and cannot establish links or authorize publication. See [ADR-017](docs/adr/017-candidate-ranking.md).

Unknown or malformed IDs return 404. Refresh returns 409 for a superseded decision, established link or unavailable required inputs. Invalid pagination returns 422 and database failures return 503.
