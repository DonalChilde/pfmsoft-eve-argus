# Market orders package architecture

## Status

**Planning in progress. Package not implemented.**

This child plan refines the market-order boundary in the
[parent architecture plan](./application-architecture.md).

Completed planning:

- Reviewed current regional acquisition, dynamic storage, scoped reads, and
  both the legacy and externally maintained summary implementations.
- Confirmed isolated development, breaking changes, and `esi_source` as the
  new package's ESI source.
- Approved updating the snippet externally so `five_orders` counts all included
  orders at or better than `five_price`, including ties. Keep deterministic
  order-ID tie breaking and exclusion of zero-volume orders before calculation.
- Approved retaining only the latest successful regional snapshot. Failed
  refreshes must preserve it; open readers may finish against their pinned
  SQLite transaction.

Remaining:

- Review the proposed storage, read, freshness, and error contracts below.
- Update the externally maintained snippet's `five_orders` calculation and
  bring that updated snippet into Argus before implementing summary generation.
- Approve performance budgets and run representative offline measurements.
- Select the simplest summary strategy that meets those budgets.
- Implement and validate the package independently of consumers.

The query-time baseline and cache design below are **recommendations**, not
implemented behavior or approval to add every candidate backend. No Argus
workload benchmark has been run for this plan.

## Goal and isolation

Create `pfmsoft.eve_argus.market_orders` as an independent capability for
regional order snapshots, coherent scoped reads, freshness, and summaries.
Typical The Forge datasets exceed 400,000 orders. Treat that as a baseline,
not an upper limit.

The package owns:

- an independent SQLite database, schema checks, resource lifetime, and
  transactional regional publication;
- typed order records, snapshot identity, update state, and package errors;
- freshness-controlled acquisition through an injected `EsiSource`;
- region, system, location, type, and side queries;
- summary calculation using the externally maintained snippet;
- a disposable summary cache only if measurements justify it.

This phase must not:

- change consumers, CLI commands, reports, application workflows, settings,
  resource composition, or their imports;
- migrate or delete any existing dynamic or history database;
- dual-write orders, install compatibility adapters, or preserve legacy
  models and schema as new public contracts;
- add direct HTTP requests, paging, retry policies, worker controls, or ESI
  compatibility-date overrides;
- add structure-order acquisition, live name resolution, report formatting,
  trade matching, or buy-order fulfilment calculations.

The existing dynamic order implementation remains operational. The new store
must use an explicit, separate path during isolated development.
[`market_orders_database`](../../../src/pfmsoft/eve_argus/settings.py) is
configured but not currently used for order storage. Wiring it into resources
and consumers belongs to a later cutover, not this phase.

## Current evidence

| Area                                                                          | Verified current behavior                                                                                        | Design consequence                                                                             |
| ----------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| [ESI source](../../../src/pfmsoft/eve_argus/esi_source/source.py)             | `region_market_orders()` returns one `RegionMarketOrdersResponse`.                                               | Inject this source rather than the legacy fetch package.                                       |
| [Request builder](../../../src/pfmsoft/eve_argus/esi_source/requests.py)      | Requests the whole region with `order_type="all"` and the pinned compatibility date.                             | Scope filtering belongs to local queries; do not fetch each type separately.                   |
| [Source models](../../../src/pfmsoft/eve_argus/esi_source/models.py)          | Orders are a materialized list; prices are floats; metadata has receipt and optional expiry timestamps.          | Do not claim bounded-memory, page-by-page acquisition. Convert prices explicitly at ingestion. |
| [Source conversion](../../../src/pfmsoft/eve_argus/esi_source/responses.py)   | Validates request correlation, successful result shape, and typed response data.                                 | A source error is not a successfully empty regional snapshot.                                  |
| [Legacy writes](../../../src/pfmsoft/eve_argus/dynamic/write.py)              | Stores response metadata and full order rows transactionally in dynamic storage.                                 | Reference only; do not import the old writer or reuse its database.                            |
| [Legacy reads](../../../src/pfmsoft/eve_argus/dynamic/read.py)                | Supports scoped/type-filtered reads, but returns materialized tuples; a full dataset groups all regional orders. | Preserve local filtering, not whole-region materialization for each summary.                   |
| [Legacy schema](../../../src/pfmsoft/eve_argus/dynamic/table_definitions.sql) | Has a response/type/order index and persisted summary tables.                                                    | Measure new scope indexes; do not copy the old summary tables by default.                      |
| [Summary snippet](../../../src/pfmsoft/eve_argus/snippets/order_summary.py)   | Uses Decimal prices, per-side sorting, outlier filtering, and volume-based 5% depth.                             | Adapt and call the snippet; do not maintain another Python algorithm.                          |

The source returns the assembled paginated result, not an iterator over order
pages. Raw transport data and typed data may coexist during conversion;
measure that peak separately from storage and querying. Regional pages also
do not establish a single ESI-side instant in time. Atomic Argus publication
provides local read coherence, not a stronger upstream snapshot guarantee.

The convenience source method has no progress callback. Progress rendering
is out of scope. If a later consumer needs acquisition progress, use or extend
the source boundary deliberately; do not reach into Eve Link from this package.

## Approved summary semantics

Use the
[maintained snippet](../../../src/pfmsoft/eve_argus/snippets/order_summary.py)
through a small package-owned adapter. Do not edit the externally maintained
snippet to suit the storage model, import its executable network example, or
copy its algorithm into a second package implementation.

The snippet must be updated **externally** so `five_orders` counts every included
order at or better than `five_price`, not just the orders accumulated to reach
5% volume. Bring the updated snippet into Argus before implementing the package's
summary generation. Do not add an Argus-only calculation override.

The adapter must establish these inputs before calling the snippet:

- One region, one type, one side, and one requested geographic scope.
- Positive integer IDs; booleans are not IDs.
- A finite Decimal filter factor greater than one, defaulting to `100`.
- Finite, nonnegative prices and valid nonnegative volumes.
- Only orders with positive remaining volume participate in summaries.
  Keep zero-volume source rows in raw storage, but exclude them before
  choosing the best price, filtering outliers, or counting summary orders.
- Stable ascending order-ID input for equal prices, preserving deterministic
  ordering through the snippet's stable price sort.

Region scope means all rows in that regional snapshot. System and location
are mutually exclusive narrower scopes. A location is a station or structure
ID present in the public regional response, not a promise of private structure
coverage. Geographic filtering describes order placement; it does not expand
a buy order's range or claim that it can fulfil a trade in the selected scope.

Calculate the cutoff separately for each type and side **after scope filtering**:

- Buy: include prices at or above best price / filter factor.
- Sell: include prices at or below best price * filter factor.
- Include exact cutoff boundaries.
- `total_items` and `total_orders` describe included positive-volume orders.
- `filtered_items` and `filtered_orders` describe price-outlier exclusions,
  not zero-volume rows or rows outside the requested scope.
- `avg_price` is the volume-weighted included price.
- `five_price` is the first price where cumulative best-first volume reaches
  at least 5% of the included volume.
- `five_orders` counts all included orders at or better than `five_price`:
  buy prices at or above it, and sell prices at or below it, including ties.
- `five_items` includes all volume at or better than `five_price`, including
  other orders tied at that price.
- An absent side is `None`, not a zero-price summary.

The current snippet does not yet meet the approved `five_orders` contract.
In a verified example with sell orders of 5 and 5 items at 10.00, followed by
90 items at 20.00, it returns `five_price=10.00`, `five_orders=1`, and
`five_items=10`. After the external update, `five_orders` must be `2`, matching
the legacy threshold-price order count; `five_price` and `five_items` stay
unchanged.

An all-zero-volume side currently raises an arithmetic error in the snippet.
The approved adapter guard avoids that call and returns `None`. This must be
a tested input contract, not an arithmetic-exception catch.

### Currency and arithmetic

Normalize each source float through `Decimal(str(price))`, then round to
two decimal places using explicit `ROUND_HALF_EVEN`, as the snippet does.
Persist integer cents and reconstruct exact Decimal values for calculation.
Do not claim to recover precision already lost in the source float.

Summary currency also uses explicit ties-to-even rounding. Run snippet
calculation in a local Decimal context with enough precision for the accepted
price, volume, and group-size bounds; do not let a caller's ambient Decimal
context change results. Test large weighted sums and rounding ties.

Validate per-row SQLite integer bounds explicitly. Summary totals and
price-times-volume products can exceed signed 64-bit integers even when
individual rows fit. Do not use SQLite floating-point `AVG`, `TOTAL`, or
overflowing integer `SUM` as a financial shortcut.

## Proposed store contract

### Identity and publication

Use a store identity generated at initialization and an immutable snapshot
identity generated for each accepted regional replacement. Timestamps and
row IDs are not snapshot identity. Store identity must survive ordinary
reopens and differ for a newly initialized database at the same path.

Suggested logical tables:

- Store metadata: store identity and schema/model version.
- Regional state: current successful snapshot and latest update attempt.
- Snapshot metadata: snapshot identity, region, compatibility date, source
  receipt/expiry, local acceptance time, and accepted row count.
- Orders: snapshot identity plus the complete source order fields.

Store only the latest attempt state per region unless audit-history retention
is separately approved. Keep attempt state distinct from success metadata.

A successful replacement must validate and insert all rows, switch the
regional current pointer, advance identity, record success, and remove the
previous successful snapshot in one transaction. A successful empty response
must publish an empty snapshot and remove the previous orders.

Invalid rows, duplicate order IDs within a response, mismatched region
correlation, and conversion or persistence failures must reject the whole
replacement. Never use conflict-ignore to accept a partial response.
An order ID may appear in both an old and replacement snapshot; uniqueness
must be scoped to the snapshot.

Fetch outside the write transaction. Ingest with an iterator/batches rather
than building another full regional list of converted tuples. Do not `await`
inside a SQLite transaction. Reads must not expose staged rows.

### Retention and coherent reads

Retain only the latest successful snapshot per region. Do not expire or delete
it merely because ESI freshness elapsed or a refresh failed.

A read handle begins a SQLite read transaction and resolves metadata, orders,
and summaries against that one snapshot. Existing readers may finish against
the old view after replacement; new readers see only the replacement.
Use WAL mode and separate reader and writer connections.

Explicitly requested snapshot identities no longer available to a new reader
must raise a snapshot-unavailable error. A cache entry must not resurrect them.
Close iterators/read transactions deterministically. Document that long
readers retain old WAL pages, so logical latest-only retention is not an
immediate physical disk-space guarantee.

Use one update at a time per store per process initially. Concurrent
multi-process writers are not a supported service mode. Use an expected-current
snapshot check at publication to reject an unexpected intervening replacement
rather than publishing an older in-flight fetch over newer data.
SQLite transactions still protect atomicity; a cache must not coordinate writers.

### Lifecycle and errors

Provide explicit initialization, open, and close operations. Ordinary reads
must not create missing storage. Reject foreign or unsupported schemas without
modifying them; no automatic legacy migration or database fallback.

Distinguish missing store, unavailable snapshot, invalid input, source failure,
publication conflict, and persistence failure. Preserve causes and safe
diagnostics. Do not convert database errors into empty query results.
Record expected acquisition/validation failures as failed attempts when the
store is writable. If recording the attempt itself fails, surface that storage
failure; do not imply that failure state was saved.

## Proposed updates and freshness

Use an injected `EsiSource.region_market_orders()` and the single supported
compatibility date. Verify returned region identity before publication.
Validate explicit fetch region IDs against a caller-supplied native static
snapshot. Do not resolve location names or reject valid source order types
solely because a local static release lacks them or marks them unpublished.

Recommended update outcomes: `updated`, `fresh`, `invalid`, and `failed`.
Include requested region, current success identity if any, and safe diagnostics.
Cancellation must propagate and must not publish partial data.
Storage/configuration failures should raise rather than masquerade as ordinary
ESI failures.

Recommended freshness rules:

- A future ESI expiry on the latest successful snapshot means fresh only if
  the latest completed attempt did not fail.
- Missing or elapsed expiry means eligible for refresh. Do not invent a
  fallback maximum age in this package.
- A failed latest attempt permits retry despite an earlier fresh success.
- A repeated source response may reuse the accepted snapshot if its validated
  normalized rows and metadata are identical; no needless revision or cache
  invalidation. Compare exact values or a verified canonical representation,
  not receipt timestamps alone.
- A nonidentical response must not be merged into old orders. Define handling
  of older source receipts during review; the recommended policy is to reject
  them without replacing the current success.

Reading does not trigger ESI requests. Reads of the current success may return
stale data, but must expose source timestamps, current attempt state, and
freshness as of an explicit observation time. Never label stale fallback data
as a successful refresh.

## Proposed read and summary API

Keep a small curated surface; names below describe roles, not final signatures:

- `MarketOrdersStore`: schema/resource ownership and regional update state.
- An asynchronous single-region update service using the injected source.
- A context-managed snapshot reader for one explicit region/current snapshot.
- Iterator queries for raw orders and scoped distinct type IDs.
- `summary(type_id=..., scope=..., filter_factor=...)`: a typed paired buy/sell
  result for one type.
- `iter_summaries(scope=..., type_ids=..., filter_factor=...)`: ordered per-type
  results from the same pinned snapshot, without one query per type.

Use typed, documented, slotted, keyword-only dataclasses for package contracts.
Reuse snippet calculation objects internally rather than duplicating them.
Expose package provenance around the snippet result: store/snapshot identity,
region, scope, type, normalized options, source timestamps, and algorithm version.

One summary request requires a region and type. Permit either whole-region
scope or one system/location, not arbitrary combinations. Both sides come from
one scoped read. Empty matching data returns a paired result with `None` sides
and valid provenance; an unknown snapshot is an error, not that same result.

For bulk reads, distinguish omitted type selection from an explicitly empty
selection. Recommend: omitted means types present in the scoped snapshot;
empty means no results; explicit IDs produce one result per requested type,
including empty books. Deduplicate and sort selected IDs. Validate the whole
request before yielding rows.

Do not require a bulk result to materialize every raw order. An optional
collected summary dataset can contain compact per-type results, not full books.
Every query must apply snapshot and scope predicates in SQL before conversion.

## Summary strategies to evaluate

### 1. Indexed reads plus the snippet: recommended baseline

Use SQL to select rows, then consume a cursor grouped by type. Construct
snippet orders for only the current type, calculate both sides, emit the result,
and release that group before advancing.

Advantages:

- Uses the required calculation source directly.
- Preserves exact currency and threshold semantics.
- Supports arbitrary requested scopes without precomputing every scope.
- Avoids 400,000-row Python materialization for an ordinary single-type query.

Limits:

- The snippet sorts and constructs temporary per-side lists.
- Memory is proportional to the largest selected type book, not constant.
  One unusually dominant type could still contain most regional orders.
- Iterator conversion does not make source acquisition streaming.

Candidate indexes start with:

- `(snapshot_id, type_id, order_id)`;
- `(snapshot_id, system_id, type_id, order_id)`;
- `(snapshot_id, location_id, type_id, order_id)`.

Evaluate price/side ordering or covering indexes only if query plans and
measurements justify their extra ingestion time and disk size. Do not add every
possible combination.

### 2. SQL aggregation or price-level hybrid

SQL can group volume/counts by type, side, and price, reducing Python objects.
Window functions can locate volume thresholds. However, ordinary SQL
averages, floating-point arithmetic, and integer overflow do not meet the
financial contract.

With the approved external snippet update, price-level counts and volumes can
represent both `five_orders` and `five_items`, including threshold-price ties.
Individual order sequence is no longer needed for those counts. A correct
hybrid still needs exact threshold and weighted-average arithmetic and must
prove parity with the updated snippet.

This is an experimental alternative, not approval for another maintained
summary algorithm. First prove exact parity with the snippet on the correctness
matrix. Adopt it only if the baseline misses an approved budget and the gain
justifies the extra implementation and maintenance. Reconcile any required
deviation from snippet ownership before implementation.

### 3. Precalculated summaries

Do not precompute every region/system/location/filter-factor combination.
Scope changes alter the best price, outlier cutoff, included volume, and
5% threshold. Summaries for narrower scopes cannot simply be merged into an
equivalent wider-scope summary.

A single region-wide calculation also does not answer location queries.
Reusable price-level aggregates might help later, but are additional derived
storage with revision/maintenance costs. Require evidence before adding them.

### 4. Optional revision-keyed cache

A cache helps repeated requests for the same scope, type, and options within
one retained source revision. It does not speed a first calculation after
replacement. Dataset size alone is not evidence of a useful hit rate.

If justified, cache compact per-type summary results, not regional order books
or every possible type-selection dataset. Bulk queries can reuse these entries
without duplicating whole result sets. Benchmark cache overhead and the mixed
hit/miss path as well as hits.

`diskcache-oxide` is already a
[project dependency](../../../pyproject.toml). Start with one `Cache`, not a
`FanoutCache`, for the proposed single-process service. Consider fanout only
for a measured later concurrent workload. Vendor microbenchmarks are not
Argus latency or memory evidence, and current online docs may describe newer
APIs than the installed dependency.

Cache correctness requirements:

- Key includes store identity, immutable snapshot identity, algorithm/model
  and serialization versions, region, normalized scope, type, and every
  result-affecting option, including canonical Decimal filter factor.
- Resolve authoritative snapshot availability before cache lookup. Hold a
  consistent reader through metadata resolution and any calculation.
- Cache only calculation data. Derive current freshness and attempt state
  from the store, not cached metadata.
- Replacement changes the key; cache deletion and TTL are cleanup, not the
  correctness mechanism. Database recreation changes store identity.
- Use safe primitive keys and explicit safe serialization of summary values,
  including Decimal and absent sides; no pickle.
- Give entries a bounded lifetime and size budget. Do not retain unbounded
  obsolete revisions.
- An operational cache miss/outage computes from the same authoritative
  snapshot. Log expected outages; do not broadly catch programming errors,
  unsafe-value errors, or invalid configuration.
- Keep cache files on local disk, separate from authoritative storage.
  Own and close the handle explicitly. No cache-backed locks or update state.
- Verify uncached, real-cache, disabled-cache, and cache-outage behavior.
  `NullCache` alone does not validate serialization.

A dropped cache write must affect speed only. Even if a cache is selected, the
uncached path must remain a complete, supported implementation.

Useful vendor references:
[performance](https://mkennedy.codes/docs/diskcache-oxide/user-guide/performance.html)
and
[storage and WAL](https://mkennedy.codes/docs/diskcache-oxide/user-guide/storage-and-wal.html).
Verify selected APIs against the installed version before coding.

## Offline evaluation and proposed budgets

Use generated deterministic fixtures and mocked ESI results. Do not use live
ESI, production database mutations, or historical proof scripts as evidence.
Maintain the chosen benchmark with the new package's tests or development
tooling during implementation, not as an untracked one-off result.

Evaluate 400,000 and 800,000 orders, including:

- realistic skew across many types, both sides, systems, and locations;
- a busy location and a dominant type with a very large book;
- tied prices with unequal volumes, outliers, large values, and empty scopes;
- region, system, and location queries for one, several, and all matching types;
- first queries, repeated queries, mixed hits/misses, and replacement followed
  immediately by the same requests.

Measure these stages separately:

1. Assembled raw-response to source-model conversion and peak resident memory.
1. Ingestion, index maintenance, publication, and old-row removal.
1. Metadata/type discovery, scoped row selection, conversion, and calculation.
1. Cache lookup, serialization, misses, writes, and repeated-query batches.
1. Concurrent pinned-reader/replacement behavior, WAL growth, and checkpointing.

Record Python/package versions, machine and local disk, fixture seed and
distribution, database/index size, elapsed time, p50/p95, peak resident memory,
and query plans. Distinguish summary-cache hits from a warm OS/SQLite page cache.
Do not claim cold-disk results unless that state is actually controlled.

Initial **proposed**, machine-dependent budgets for the 400,000-order fixture:

| Operation                                                     | Initial review target |
| ------------------------------------------------------------- | --------------------- |
| Typical single-type summary, warm database, no summary cache  | p95 \<= 100 ms        |
| Dominant-type summary, warm database, no summary cache        | p95 \<= 1 s           |
| All-type region summaries, no summary cache                   | p95 \<= 5 s           |
| Replacement from a prebuilt typed response, including indexes | \<= 30 s              |
| Additional ingestion memory above that prebuilt response      | \<= 256 MiB           |
| Complete offline source conversion and publication peak       | \<= 1 GiB             |

Query memory must track the largest active type group rather than the entire
selected regional dataset; record the dominant-type case separately.
Measure 800,000-row scaling before accepting these limits as production targets.
Networking is not included in the ingestion time target.

Approve or revise these budgets after the first baseline measurements. Do not
add a cache to hide a failing ingestion or peak-memory budget. If caching is
considered, replay realistic repetition and refresh patterns and compare total
batch time including first calculations and writes, not just hit latency.

## Validation and implementation phases

### Phase 1: finalize contracts and baseline evaluation

- Obtain the externally updated snippet and verify that `five_orders` includes
  every included order at or better than `five_price`. Record its version for
  calculation provenance and any cache keys.
- Review the proposed API, freshness, older/repeated-response handling, schema,
  and error taxonomy.
- Approve budgets and define representative fixture distributions.
- Measure the indexed per-type snippet baseline and its largest-book limit.
- Compare an aggregation prototype only if justified; record correctness and
  performance evidence, not speculative claims.
- Select one initial calculation path. Decide whether a cache is warranted.

### Phase 2: isolated store and queries

- Write failing tests first for initialization/schema rejection, atomic
  replacement, empty success, duplicate rejection, and failed publication.
- Implement store identity, snapshot identity, latest-only retention, state,
  and context-managed reads with the selected indexes.
- Test two regions, unchanged other-region data, pinned readers across
  replacement, unavailable snapshots, and deterministic iterator cleanup.
- Verify query plans and ingestion performance with the approved fixture.

### Phase 3: source update service

- Test fresh skipping, missing/elapsed expiry, failed-attempt retry, wrong
  region, source errors, repeated/older responses, and cancellation.
- Implement acquisition through an injected source; mock external boundaries.
- Verify failures preserve the last success and publication changes identity
  atomically. Test unexpected-current conflicts.

### Phase 4: summaries and any justified cache

- Test scoped best prices/cutoffs, exact cutoff boundaries, both sides,
  missing types, zero-volume guards, exact 5% boundaries, all orders tied at
  `five_price`, deterministic ordering, large weighted sums, and explicit rounding.
- Compare results directly with the externally updated snippet on valid
  normalized inputs.
- Test raw and bulk result provenance, empty versus omitted type selection,
  and unavailable-snapshot errors.
- If a cache is selected, test parity, replacement/recreation keys,
  serialization, expiry, disabled mode, and expected outages.
- Repeat approved performance measurements after the full path exists.

### Phase 5: isolated handoff

- Run focused tests, Ruff, formatting, and type checks with existing tooling.
- Verify the built wheel includes the independent schema and curated surface.
- Document current package APIs and operational limitations in maintained
  documentation. Update this plan's leading completion status.
- Confirm no consumer integration or existing database change occurred.

Consumer migration and legacy removal require a later reviewed cutover plan.
The isolated package is complete only when correctness, source integration,
resource lifetime, and approved performance budgets are verified.
