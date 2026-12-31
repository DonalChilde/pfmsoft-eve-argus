# EVE ESI source package

## Status

**Standalone package complete and validated; consumer integration partial.**

This child plan refines the ESI source boundary in the
[parent architecture plan](./application-architecture.md).

Completed:

- Typed request builders, response conversion, raw and batch streaming, and
  one-stop operations against the pinned `2026-11-19` compatibility date.
- Isolated tests and explicit source errors without persistence ownership.
- Optional progress reporting and observer-error handling added during the
  subsequent [market-history CLI cutover](./market-history-package.md#cli-cutover-phase).

Market-history fetching and active-type discovery now use this package.
Other acquisition workflows still need separately reviewed integration plans.
The original isolated-package phase below did not authorize those migrations;
its stop boundary is historical, not a claim that no consumer uses the package.

Read the relevant ESI sections in
[`application-architecture.md`](./application-architecture.md) and verify the
current code before each implementation slice. This plan refines that
architecture for the isolated package phase.

## Goal

Provide a small, typed Eve-Argus package that constructs ESI requests through
`pfmsoft-eve-link`, consumes their results, and converts successful responses
into validated Eve-Argus ESI models.

The source package must be useful and testable on its own. It must not own
durable persistence or report workflows.

## ESI compatibility policy

Eve-Argus supports one ESI compatibility date at a time. The selected schema
date is `2026-11-19`; build the response models against that schema. Define the
date once in code and use it for every ESI request:

```python
ESI_COMPATIBILITY_DATE = "2026-11-19"
```

Do not select the date dynamically or allow callers to override it per request.

This is a deliberate compatibility limit. A newer ESI schema or compatibility
date requires an Eve-Argus code update to revise the constant, verify and update
the affected models, and test the response conversions. Eve-Argus does not
promise simultaneous support for multiple compatibility dates.

## Boundary

Create a new `pfmsoft.eve_argus.esi_source` package. Keep the existing
`pfmsoft.eve_argus.esi` package separate and treat it only as a source of
behavioral reference where useful. Do not import its implementation into the
new package or preserve its API through compatibility layers. Consumer
migration belongs to the later integration plan.

The package owns:

- typed ESI request construction for supported operations;
- execution through an injected `EveLink` client;
- request batching that is specific to an ESI operation, such as universe
  name lookups;
- conversion and validation of successful ESI responses into typed
  Eve-Argus response models;
- convenience operations that compose request construction, execution, and
  conversion for supported endpoints;
- source-level errors and response metadata needed to describe fetch outcomes;
- a small, documented public package surface.

The package does not own:

- creating or configuring `EveLink`, credentials, or application settings;
- HTTP transport, authentication, rate limiting, HTTP caching, or generic
  pagination, which belong to `eve-link`;
- update-if-expired policy, database writes, transactions, or persistence;
- application workflows, reports, CLI commands, or presentation;
- dataset-specific business calculations.

Consumers may pass an `EveLink` instance and receive typed source results.
They must not pass database connections into this package.

## Proposed package API

The new package has a breaking API. Do not preserve the current `esi.fetch` or
`esi.validate` call patterns. Do not add compatibility exports, shims, or
adapters. Keep current consumers and the old `esi` package untouched in this
package phase. Record consumer migration needs for the later integration plan.

Expose three explicit layers under `pfmsoft.eve_argus.esi_source`:

1. `requests.py` provides typed request builders. Each public builder returns
   an `eve-link` `EsiRequest`. Keep request chunking for size-limited operations
   private to their one-stop methods.
2. `source.py` provides `EsiSource`, which receives an injected `EveLink` and
   executes requests. `fetch_raw(request)` returns the corresponding
   `EsiResult`. `fetch_many(requests)` provides a context-managed asynchronous
   stream of `EsiResult` values with the correlation EveLink provides,
   including individual failures.
3. `responses.py` provides converters that validate successful `EsiResult`
   values and convert them into endpoint-specific Argus response models.
   `models.py` and `errors.py` hold the package's public models and errors.

`EsiSource` also provides endpoint-specific convenience operations that
compose these layers. They do not replace the independently usable request
builders, raw fetch methods, or converters.

Illustrative usage:

```python
from pfmsoft.eve_argus.esi_source import EsiSource, requests, responses

source = EsiSource(eve_link)
request = requests.market_history(region_id=region_id, type_id=type_id)
raw_result = await source.fetch_raw(request)
history = responses.market_history(raw_result)
```

For a large batch, handle each result before the next one is needed:

```python
from pfmsoft.eve_link import EsiSuccess

market_requests = (
    requests.market_history(region_id=region_id, type_id=type_id)
    for type_id in type_ids
)
async with source.fetch_many(market_requests) as results:
    async for result in results:
        if isinstance(result.result, EsiSuccess):
            history = responses.market_history(result)
            await handle_history(history)
        else:
            await handle_failure(result)
```

`handle_history` and `handle_failure` represent caller-owned handling; the
source package does not persist data.

### One-stop operations

Propose one-stop methods on `EsiSource` for the supported endpoints. A
single-request method returns its validated response model:

```python
history = await source.market_history(region_id=region_id, type_id=type_id)
```

Batch-capable methods use a context-managed async stream. For example,
`market_histories(*, region_id: int, type_ids: set[int])` streams outcomes
containing `MarketHistoryResponse` models, one per requested type:

```python
from pfmsoft.eve_argus.esi_source import FetchSuccess

async with source.market_histories(
    region_id=region_id, type_ids=type_ids
) as outcomes:
    async for outcome in outcomes:
        if isinstance(outcome, FetchSuccess):
            await handle_history(outcome.value)
        else:
            await handle_failure(outcome)
```

`MarketHistoryResponse` is the proposed top-level response model for one
region/type request, including its history data and relevant metadata; it is
not one market-history day. Model and method names remain subject to API
verification.

Universe-name lookup is a one-stop aggregate operation:

```python
names = await source.universe_names(ids=type_ids)
```

`universe_names` internally splits the IDs to fit ESI request limits, validates
each response and returns one `UniverseNamesResponse` containing all requested
IDs and all returned names. Callers do not construct, consume or see the
individual requests or their chunk boundaries. Reject an empty ID set with a
typed input error before making any ESI request. If any internal request or
conversion fails, raise a typed aggregate source error and do not return a
partial `UniverseNamesResponse`.

For a successful aggregate, `metadata.received_at` is the latest receipt time
among its internal responses. `metadata.expires_at` is the earliest expiry
when every response has an expiry; if any expiry is missing, the aggregate
expiry is `None`.

Other endpoints should use single-request methods unless operation-specific
batching is useful or required; do not manufacture a batch API for every
endpoint.

The proposed batch outcome is a typed success-or-failure union:

- `FetchSuccess[T]` contains the validated model and its correlated raw
  `EsiResult`.
- `FetchFailure` contains the original raw `EsiResult` and a typed error
  describing an individual request failure or response-conversion failure.
  Preserve the result even when request correlation is missing or malformed.
  Expose request identity only when it validates, and report invalid
  correlation explicitly without inventing an identity.
- Both variants retain available request identity and metadata through the raw
  result. `FetchSuccess` requires valid correlation; `FetchFailure` may contain
  an uncorrelated result.
- An individual failure is yielded as an outcome and does not stop other
  results from being processed. A job-level failure or cancellation propagates
  instead of being reported as an individual request outcome. Previously
  handled results are not rolled back.
- Single-request convenience methods raise a typed source error on request or
  conversion failure. They do not return empty success-shaped data.
- Convenience methods compose the existing builders, raw execution, and
  converters. They inherit the same cleanup, correlation, streaming,
  backpressure, and no-persistence rules. An empty `fetch_many` input yields
  no outcomes; `universe_names` rejects an empty ID set.

The public surface should include:

- `EsiSource`, without creating or configuring its `EveLink` dependency;
- one-stop endpoint methods, including the streaming market-history method and
  the aggregate `universe_names` method;
- request builders for individual ESI requests; universe-name chunking remains
  private to `EsiSource.universe_names`;
- converters for successful responses and the endpoint-specific response
  models they produce;
- typed batch success and failure outcomes;
- typed package errors or diagnostics for malformed correlation, invalid
  response data, and schema-compatibility findings, as supported by the
  verified `eve-link` contract.

Use `eve-link`'s `EsiRequest` and `EsiResult` as the canonical request and raw
result types; do not duplicate their transport or outcome models. Raw results
must preserve the success or failure outcome, available request correlation,
and receipt and expiry metadata exactly as EveLink provides them. Validate
correlation before conversion. Missing or malformed correlation remains an
explicit failure and must not be replaced with an invented identity.
Conversion must not turn a failed result into empty successful data. For
batches, deliver every published result with its available correlation when the
caller consumes the entire stream. Verify the remaining schema-reporting
details below; do not invent schema metadata.

### Batch streaming contract

- Accept synchronous iterables of `EsiRequest` values without requiring callers
  to build a complete request list. Support an empty input with an empty stream.
- Yield each result as it becomes available; do not promise input order.
  Preserve `input_index`, the sanitized request when correlation is valid, and
  the original outcome. If correlation is absent or malformed, preserve the
  raw result and report the problem without inventing an identity. Do not
  collect, sort, or combine the complete result set inside the source package.
  Individual request failures remain results; callers choose how to handle
  them.
- Process and validate streamed inputs incrementally. An input or job error can
  occur after earlier results have been handled; propagate it rather than
  presenting the batch as complete. Do not promise rollback of caller work.
- Use an async context manager for deterministic job cleanup. Exhaustion
  observes terminal job errors before exit. On early exit, cancellation, or
  a consumer exception, close the underlying job and propagate the exception.
  Early closure cancels unfinished work and discards undelivered results; it
  does not imply a complete batch.
- Do not add an unbounded result buffer. Respect `eve-link` backpressure and
  verify its actual buffering and input-consumption behavior. This avoids
  retaining all batch results in the source package; it does not guarantee
  constant total memory or limit the size of one paginated response.

The installed `eve-link` contract currently supports iterable inputs and a
bounded result queue. Its job yields results in publication order, which may
differ from input order, and reports invocation-level failures after queued
results. Recheck that contract in the verification step before implementation.
For example, one region's market-history update may submit about 14,000
requests; callers must be able to handle results throughout that run.

The no-collection rule above applies to `fetch_many`. The one-stop
`universe_names` method is an explicit exception: it materializes the complete
typed aggregate response, as required by its public contract.

## Proposed models

These are proposed source-response models, not storage or business models.
Each top-level response model represents one logical source operation and its
complete response, including a paginated response assembled by `eve-link`.
`UniverseNamesResponse` is an aggregate exception: it represents one caller
lookup across multiple internal ESI requests. A response model does not
represent one row in its response data. Use the `Response` suffix for top-level
models; use dataset-qualified names for nested models.

The field inventory below uses the existing ESI models as a starting point.
Verify field names, types, optionality and enum values against the selected ESI
schema and `eve-link` contract before implementation. Do not treat this
inventory as a verified external schema or preserve old model names for
compatibility.

### Shared metadata and outcomes

- `ResponseMetadata`: `received_at` and `expires_at` are UTC ISO 8601 strings,
  matching `eve-link`; `received_at` is required and `expires_at` is optional.
  Keep these values as strings. Callers can parse them with `Whenever.Instant`
  when they need date/time operations. Missing receipt time or malformed
  timestamps cause a typed conversion error; an absent expiry is not an error.
- Each successful response model contains `metadata: ResponseMetadata`, its
  request-specific dataset identifiers, and its validated response data.
  Preserve source metadata through correlated raw results rather than
  inventing values. For the aggregate `UniverseNamesResponse`, keep per-request
  metadata internal and use the documented aggregate metadata rule.
- `FetchSuccess[T]`: `value: T` and the correlated raw `EsiResult`.
- `FetchFailure`: the original raw `EsiResult` and a typed request or
  conversion error. Preserve it if correlation is missing or malformed; expose
  request identity only when it validates and report invalid correlation
  explicitly without inventing an identity.
- `FetchOutcome[T]`: the union `FetchSuccess[T] | FetchFailure` for streaming
  convenience operations. Job errors and cancellation are not outcomes.
- The one-stop `universe_names` aggregate returns `UniverseNamesResponse`
  directly on complete success. It raises a typed aggregate source error with
  request or conversion failures if any internal request fails.

### Endpoint response models

All response models below also include `metadata: ResponseMetadata`. `list[...]`
describes one logical response, not an instruction to collect a batch of
responses.

| ESI operation                              | Proposed top-level model        | Request identity and response data                                         |
| ------------------------------------------ | ------------------------------- | -------------------------------------------------------------------------- |
| `GetMarketsRegionIdHistory`                | `MarketHistoryResponse`           | `region_id: int`, `type_id: int`, `history: list[MarketHistory_Day]`       |
| `GetIndustrySystems`                       | `SystemCostIndicesResponse`       | `systems: list[SystemCostIndices_System]`                                  |
| `GetMarketsRegionIdOrders`                 | `RegionMarketOrdersResponse`      | `region_id: int`, `orders: list[RegionMarketOrders_Order]`                 |
| `GetMarketsPrices`                         | `MarketPricesResponse`            | `prices: list[MarketPrices_Price]`                                         |
| `PostUniverseNames`                        | `UniverseNamesResponse`           | `requested_ids: list[int]`, `names: list[UniverseNames_Name]`              |
| `GetCorporationsCorporationIdIndustryJobs` | `CorporationIndustryJobsResponse` | `corporation_id: int`, `jobs: list[CorporationIndustryJobs_Job]`           |
| `GetCorporationsCorporationIdBlueprints`   | `CorporationBlueprintsResponse`   | `corporation_id: int`, `blueprints: list[CorporationBlueprints_Blueprint]` |
| `GetUniverseTypes`                         | `UniverseTypeIdsResponse`         | `type_ids: list[int]`                                                      |
| `GetMarketsRegionIdTypes`                  | `RegionMarketTypeIdsResponse`     | `region_id: int`, `type_ids: list[int]`                                    |

`UniverseNamesResponse` represents one complete logical name lookup across all
internal request chunks. Preserve all requested IDs from valid correlation
data, even when a response omits an ID. If required IDs cannot be recovered,
report a correlation error. Merge names from every successful chunk. Do not
expose per-chunk metadata or outcomes; summarize metadata as specified above
and report any failed chunk through the typed aggregate source error.

### Nested response models

The following fields describe the proposed payload content. Use appropriate
validated Python types; verify date and timestamp representations before
finalizing the API.

- `MarketHistory_Day`: `date`, `average`, `highest`, `lowest`, `order_count`,
  and `volume`.
- `SystemCostIndices_System`: `solar_system_id` and `cost_indices`, a list of
  `SystemCostIndices_Activity` values. Each activity has `activity` and
  `cost_index`.
- `RegionMarketOrders_Order`: `order_id`, `type_id`, `location_id`,
  `system_id`, `is_buy_order`, `issued`, `duration`, `min_volume`, `price`,
  `range`, `volume_remain`, and `volume_total`.
- `MarketPrices_Price`: `type_id`, optional `average_price`, and optional
  `adjusted_price`.
- `UniverseNames_Name`: `id`, `name`, and `category`.
- `CorporationIndustryJobs_Job`: `job_id`, `activity_id`, `blueprint_id`,
  `blueprint_location_id`, `blueprint_type_id`, `duration`, `end_date`,
  `facility_id`, `installer_id`, `location_id`, `output_location_id`, `runs`,
  `start_date`, and `status`; optional `completed_character_id`,
  `completed_date`, `cost`, `licensed_runs`, `pause_date`, `probability`,
  `product_type_id`, and `successful_runs`.
- `CorporationBlueprints_Blueprint`: `item_id`, `type_id`, `location_id`,
  `location_flag`, `quantity`, `time_efficiency`, `material_efficiency`, and
  `runs`. Preserve ESI's original, copy, and stack sentinel values.

Use typed enums where appropriate for activity, name category, job status, and
blueprint location flag. Verify their values against the supported ESI schema;
do not assume the old enum lists are complete.

## Legacy implementation reference

The existing source code is split across:

- `src/pfmsoft/eve_argus/esi/fetch.py`: builds `EsiRequest` values, executes
  jobs, and returns `EsiResult` values;
- `src/pfmsoft/eve_argus/esi/validate.py`: validates successful results and
  converts them into response models;
- `src/pfmsoft/eve_argus/esi/models.py`: defines Pydantic response models;
- `src/pfmsoft/eve_argus/fetch_esi/`: combines source calls with freshness
  checks and database writes.

Use this code to verify existing endpoint behavior, not as a compatibility
contract or a dependency of `esi_source`. Reuse model definitions only when
they fit the new API and package ownership.

Existing source operations cover market history, system cost indices, regional
market orders, market prices, universe names, corporation industry jobs,
corporation blueprints, universe type IDs, and regional market type IDs.
Universe name requests are batched to fit ESI's request-body limit.

The original legacy ESI tests were mixed into broader test modules. The new
package now has focused tests under `tests/pfmsoft/eve_argus/esi_source/` and
can be tested without running consumer workflows.

## Implementation decisions

- Keep the package focused on source acquisition and response conversion.
- Inject `EveLink`; do not create a second HTTP client or duplicate its policies.
- Preserve request correlation, receipt time, optional expiry, and the
  original success or failure outcome.
- Consume and close single-request jobs before returning. Keep batch jobs open
  only within their stream context and close them on every exit path. Propagate
  cancellation and unexpected job errors.
- Do not turn ESI failures into success-shaped empty data.
- Validate language, endpoint inputs, and authorization identity before
  submitting each request.
- Keep operation-specific batching in this package. Preserve the correlation
  and outcome of each result in a batch; do not discard partial failures.
- Keep universe-name request chunking private. Its one-stop method returns one
  complete `UniverseNamesResponse`, not one response or outcome per chunk.
- Define the selected schema's compatibility date once as
  `ESI_COMPATIBILITY_DATE` and apply it to every request. Do not expose a
  per-request or user-configurable compatibility-date override.
- Provide one-stop single-request operations and batch operations where useful.
  Stream typed success-or-failure outcomes for batches so individual failures
  do not prevent handling other results.
- Use explicit, typed errors for invalid or incomplete response data. Keep
  transport/job failures distinct from response-validation failures.
- Inspect the actual `eve-link` contract before implementing schema-change
  reporting. Use response/schema metadata when `eve-link` exposes it to
  identify schema incompatibility. Otherwise report typed response-validation
  errors without classifying them as schema incompatibility. Do not invent a
  parallel schema registry or duplicate `eve-link` machinery.
- Build the new `esi_source` package without compatibility exports, shims, or
  adapters for the old `esi` package. Do not edit that package,
  `fetch_esi`, application workflows, report code, CLI code, or their
  persistence policy in this phase. Record consumer migration needs for the
  later integration plan.

## Work plan

Complete these steps in order. Keep each change focused, tested, and committed.

### 1. Verify the source contract — complete

- Before implementation, capture results from the full maintained test suite.
  Record existing failures as the regression baseline. Baseline captured on
  2026-12-30 with
  `uv run --no-sync pytest -o log_file=dev/tmp/esi-source-baseline.log`:
  1,750 passed, 35 warnings, and 15 setup errors. All 15 errors are in
  `tests/test_market_order_summary_performance_proof.py` and report
  `ModuleNotFoundError: No module named 'market_order_summary_performance'`.
- Read the installed `pfmsoft-eve-link` request, job, result, error, and
  cancellation APIs.
- Confirm which endpoint operations are required by the current source layer.
- Confirm how `eve-link` handles pagination, authentication, rate limits,
  caching, response headers, and request correlation.
- Verify iterable input, result ordering, buffering, terminal errors, and job
  cleanup against the installed `eve-link` version.
- Inspect the existing `esi` models and nearby tests. Treat observed behavior
  as evidence; do not infer undocumented `eve-link` behavior.
- Verify the proposed package API and error contract above against observed
  `eve-link` behavior before broad edits.

**Exit criterion:** the package's responsibilities and the boundary with
`eve-link` are explicit, with no unresolved assumption about job lifetime,
result correlation, or the proposed public API.

### 2. Define the package API — complete

- Establish which request, response, result, metadata, and error types callers
  may import from `pfmsoft.eve_argus.esi_source`.
- Separate request execution from response conversion in the public contract.
- Define the one-stop single-request and streaming batch methods as
  compositions of those independent layers, including their outcome types.
- Define single-result and multi-result behavior, including empty batches,
  partial failures, malformed correlation data, and early stream closure.
- Preserve response receipt and expiry timestamps as UTC ISO 8601 strings.
  Callers can use `Whenever.Instant` for date/time operations.
- Keep endpoint-specific models in the ESI package unless they carry business
  semantics owned by another capability.

**Exit criterion:** the source package exposes a small typed contract without
exposing database, CLI, or report types, and has no compatibility dependency
on the old package.

### 3. Complete request construction and execution — complete

- Implement or refine request functions for every operation in the supported
  source list.
- Validate required IDs, language values, credentials, and other arguments
  before submitting each request.
- Use `ESI_COMPATIBILITY_DATE` (`2026-11-19`) for every request, and preserve
  authorization identity in authenticated requests.
- Consume complete single-request jobs and stream batch results as they arrive.
  Close jobs on normal completion, early exit, failure, and cancellation.
- Batch universe-name lookups within the documented ESI limit and retain
  request/result correlation.
- Let `eve-link` own transport concerns, pagination, retries, rate limiting,
  authentication, and HTTP caching.

**Exit criterion:** every supported operation creates the expected typed
request and exposes its source outcome without hidden failures. Batch callers
can process results incrementally without accumulating the complete result set.

### 4. Complete response conversion — complete

- Convert successful ESI responses into validated Eve-Argus response models.
- Retain request parameters needed to identify the returned dataset.
- Preserve receipt and expiry metadata; handle missing or invalid metadata
  explicitly.
- Validate the result type before reading response data.
- Give model-validation failures enough endpoint and field context to diagnose
  invalid payloads and investigate potential schema changes.
- Define and test how multi-request operations combine or expose individual
  validated responses without losing failures.
- Implement the one-stop operations using the request builders, raw execution,
  and converters. Stream a typed outcome per batch result.

**Exit criterion:** all supported successful response shapes convert into
typed models, and invalid, incomplete, or failed results remain explicit.

### 5. Add isolated tests and package documentation — complete

Add focused tests in `tests/pfmsoft/eve_argus/esi_source/` for:

- each supported request's operation ID, parameters, headers, and authorization;
- consistent use of the single compatibility date across requests;
- successful result conversion and metadata preservation;
- ESI failure results and job-level failures;
- one-stop single-request success and typed failures;
- one-stop market-history streaming with successful records and individual
  request or conversion failures interleaved, preserving correlation and
  continuing after each individual failure;
- a result handled before the batch completes, out-of-order results, lazy
  synchronous-generator input, empty input, and no source-level accumulation
  of the complete result set;
- a large simulated batch, including a slow consumer and backpressure, without
  live requests;
- job cleanup on normal completion, early exit, consumer exception, and
  cancellation; terminal errors after earlier results are delivered;
- missing request correlation and missing receipt/expiry metadata;
- malformed response data and useful validation errors;
- language validation before submitting the affected request;
- universe-name one-stop aggregation across request-limit chunks, correlation,
  aggregate metadata, empty-input rejection, and typed aggregate errors for
  partial failures;
- schema-incompatibility diagnostics only when supported by explicit
  `eve-link` evidence; otherwise verify typed response-validation errors.

Mock `EveLink` at the package boundary. Tests must not use live ESI, credentials,
or network access. Document only the source package's public contract and
ownership boundary.

**Exit criterion:** the focused test suite verifies source behavior without
requiring application databases, CLI context, or report fixtures.

### 6. Verify the package before integration — complete

- Run the focused `esi_source` package tests.
- Run Ruff, formatting, and `ty` checks for the changed package and tests.
- Rerun the full maintained test suite and compare its results with the
  pre-implementation baseline. Confirm there are no new failures. Record
  unrelated baseline failures. Do not treat failures as expected because of
  the new package API; consumer migrations belong to the later integration
  plan.
- Confirm the package imports through its public `esi_source` surface and
  performs successful mocked single-request and streaming request-to-model
  flows, both through the separate layers and through one-stop methods.
- Record completed behavior, validation results, and any limits in this prompt.

**Exit criterion:** the source package is independently usable, fully tested
against a mocked `eve-link` boundary, and expected consumer migrations are
recorded for the separate integration plan.

## Implementation result

Implemented `pfmsoft.eve_argus.esi_source` with typed request builders,
msgspec response models and converters, source errors, raw result streaming,
market-history outcome streaming, and complete universe-name aggregation.
The package uses the pinned `2026-11-19` compatibility date and does not import
the existing `esi` package or configure EveLink.

Original isolated-package validation completed:

- Focused package tests: 50 passed.
- Full test suite: 1,800 passed, 35 warnings, and 15 setup errors. This matches
  the baseline's 15 errors in
  `tests/test_market_order_summary_performance_proof.py`, all caused by the
  missing `market_order_summary_performance` module.
- Ruff lint, Ruff formatting check, and `ty` checks passed for the package and
  its tests.
- The 125 corporation blueprint location flags match the pinned schema.
- Response validation uses `msgspec`; Pydantic is not required by this package.

## Original stop boundary and remaining integration

The isolated-package phase stopped after the preceding criteria. It did not
migrate storage updates or consumer workflows.

The market-history child plan subsequently integrated fetching and active-type
discovery, including optional progress reporting and `ObserverError`. The
latest full regression record, after native static cutover, is 1,625 tests
passed with 35 existing warnings; the older baseline setup errors above are
historical, not current failures.

For remaining consumers, write separately reviewed integration plans. Map
each consumer to the new source contract, identify which existing
`fetch_esi` responsibilities remain with storage owners, and specify the
integration order and regression tests. Do not begin that integration until
the relevant plan is reviewed.
