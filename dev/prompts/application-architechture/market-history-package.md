# Market history package architecture

## Status

**Planning.** This plan covers package architecture and implementation in
isolation. Do not update application, CLI, report, calculation, or other
consumer code. Consumer migration requires a separate plan.

The package may use the implemented `esi_source` package for ESI requests. It
may use the native `static` package where a real static-data invariant requires
it, but its first API should accept explicit region and type IDs and avoid a
static-data dependency.

The current `pfmsoft.eve_argus.market_history` package contains the previous
implementation and remains in use by existing consumers. Develop the new
package independently as `pfmsoft.eve_argus.market_history_new`. This is a
temporary name; it may be refactored when the legacy code is removed. Its API
and schema may be breaking; do not add compatibility adapters or shims.

Read the market-history sections in
[`application-architecture.md`](./application-architecture.md) and review the
current package before implementation. The ESI source contract is recorded in
[`esi-source-package.md`](./esi-source-package.md).

## Goal

Create a new, independently developed package with a clear, testable boundary
for persisting, reading, updating, and summarizing regional daily market
history. It must own its SQLite lifecycle and data contracts. It must not own
selection workflows, reports, CLI behavior, or presentation.

## Scope

The package owns:

- typed market-history keys, response metadata, daily records, and update
  outcomes;
- the market-history database schema, connection lifecycle, transactions,
  reads, writes, and data revisions;
- freshness checks and updates through an injected `EsiSource`;
- summary adaptation using the externally maintained market-history snippet;
- package-level errors and a small project-internal entry surface.

This plan does not:

- change consumers or their imports, including legacy imports from
  `pfmsoft.eve_argus.market_history`;
- migrate `application`, `fetch_esi`, CLI, reports, calculations, or
  `EveArgusResources`;
- add type selection, active-market discovery, progress rendering, or report
  behavior to this package;
- change application settings or the configured legacy database path;
- add summary caching before its invalidation contract and value are proven;
- add Pydantic. `esi_source` already validates ESI data with msgspec.

Keep the previous package, its schema, and its consumers untouched. The new
package may use breaking models, API contracts, and schema. Do not import or
reuse the previous market-history implementation, and do not add compatibility
code. Use a separate database path during isolated development so the new
schema cannot affect legacy readers or writers. Data migration and consumer
cutover belong to a later plan.

## Current implementation

The existing package is
[`src/pfmsoft/eve_argus/market_history`](../../../src/pfmsoft/eve_argus/market_history).
Argus configures a separate `market-history-db.sqlite` file in
[`settings.py`](../../../src/pfmsoft/eve_argus/settings.py).

Current behavior and boundaries:

- `models.py`, `read.py`, `write.py`, `history_summary.py`, and
  `table_definitions.sql` provide the current model, SQLite, and summary code.
- `read.py` and `write.py` accept caller-owned SQLite connections. The
  connection lifecycle is currently managed by `EveArgusResources` and other
  application code.
- [`fetch_esi/market_history.py`](../../../src/pfmsoft/eve_argus/fetch_esi/market_history.py)
  performs freshness checks, fetches through the legacy `esi` package,
  validates, and writes. Its bulk sibling adds worker and failure-limit
  behavior.
- `market_history/update.py` contains a commented-out earlier updater, not an
  active package API.
- `market_history_response` stores response metadata, including successful
  empty responses. `market_history` stores one effective row per
  region/type/date and replaces that row on conflict. Response rows are unique
  by received timestamp and region/type; daily rows do not link to a specific
  response row.
- The schema declares `market_history_summary`, but the package has no
  current read/write path for that table.
- The package-local
  [`history_summary.py`](../../../src/pfmsoft/eve_argus/market_history/history_summary.py)
  calculates a summary. The externally maintained
  [`snippets/market_history_summary.py`](../../../src/pfmsoft/eve_argus/snippets/market_history_summary.py)
  also provides the summary algorithm and already has focused tests.
- Prices are currently stored as integer cents. The ESI source response uses
  floats; the summary snippet converts through `Decimal(str(value))` and
  rounds summary values to two decimal places. The existing package summary
  does not apply that same explicit rounding.
- The new
  [`EsiSource`](../../../src/pfmsoft/eve_argus/esi_source/source.py) exposes
  one-item and per-region multi-item history operations. The multi-item
  operation accepts type IDs and yields a typed success or failure for each
  request.

These facts describe the legacy implementation. They are context for planning,
not compatibility requirements or code to reuse.

## Proposed package boundary

Create `pfmsoft.eve_argus.market_history_new`. Do not extend or replace
`pfmsoft.eve_argus.market_history` while its consumers remain unchanged. The
new package owns a separate schema and accepts its database path explicitly;
do not open or migrate the legacy database during isolated development.

Use these conceptual layers:

1. **Models and errors** define region/type keys, daily records, response
   provenance, revisions, and explicit update outcomes.
2. **Store** owns a database connection opened from a path supplied by its
   caller. It provides typed reads and atomic writes without exposing raw SQL
   to package callers.
3. **Service** receives a store and an `EsiSource`. It checks freshness,
   fetches, converts, and commits one response at a time.
4. **Summary adapter** converts stored daily records to the input expected by
   the maintained snippet, then attaches package-owned key and provenance
   metadata to the result.

Candidate operations should cover:

- read one response's latest metadata and the effective daily records for a
  region/type pair;
- read a bounded inclusive date range in a documented order;
- update one pair if it is stale;
- update a finite set of type IDs for one region and return typed outcomes for
  every requested pair;
- calculate a summary for an explicit, normalized date window.

Bulk package APIs should accept ordinary typed IDs or keys. They must not
require callers to generate ESI requests or provide an async request stream.
The service may consume `EsiSource.market_histories()` internally. Application
failure thresholds, region selection, progress events, and output remain
outside the package.

The package must not construct `EveLink`, read credentials, or accept ESI
compatibility-date overrides. `esi_source` owns those policies. Preserve
`received_at` and `expires_at` as UTC ISO datetime strings and use
`Whenever.Instant` for time comparisons.

## Persistence and consistency contract

Before defining the new schema, settle the following contracts:

- Keep a successful response's metadata even when its history list is empty.
  An empty response is valid source state and still has freshness information.
- Write response metadata, daily-record changes, and the affected
  region/type data revision in one transaction. A failed validation or write
  must not advance freshness or revision state.
- Define whether a response is an immutable source snapshot or whether the
  database stores only the latest effective daily row plus response metadata.
  If records remain latest-per-date, record which successful response last
  supplied each row when that provenance is needed.
- Define what happens to dates absent from a newly fetched response. Treat the
  legacy merge behavior as evidence only; choose the new behavior after the
  ESI response's replacement semantics are verified.
- Treat ESI expiry and any Argus-specific expiry as distinct concepts. The
  current writer sets `argus_expires_at` equal to ESI `expires_at`; do not keep
  two fields unless Argus has a separate policy.
- Verify whether integer cents preserve the required source precision. Do not
  lose source precision merely because the current schema stores cents.
- Define retention for response metadata and any superseded daily records.
  Expiry controls refresh eligibility; it does not by itself authorize deleting
  historical data.

Maintain a monotonic revision for each region/type pair. Advance it in the
same transaction when the effective daily data changes, including corrections
and deletions. A metadata-only refresh need not invalidate a calculated
summary. If a cache is added later, its key must include this data revision,
the normalized date window, model/algorithm versions, and every other
result-affecting option.

The new schema does not need to preserve the legacy tables or reader/writer
contracts. Test it from a clean database. If eventual data migration is
needed, design and test it as part of the later cutover plan rather than
coupling it to the isolated package.

## Summary contract

Use the externally maintained market-history summary snippet as the algorithm
source. Do not copy its calculation into another implementation. Keep
conversion and metadata adaptation in the market-history package.

The package must document and test:

- inclusive ISO-date windows and the requested order of returned records;
- summary `start` as the newest requested date and `end` as the oldest;
- missing-day behavior and zero-volume behavior;
- the snippet's two-decimal rounding;
- how the package adds region, type, and source metadata to the summary;
- behavior when the requested window has no source records.

Compare the existing package calculation with the maintained snippet before
removing or replacing any implementation. The schema's summary table is
currently unused. Do not persist summaries or add a cache in the first
implementation slice. Revisit storage only after result parity, revision
invalidation, and measured performance justify it.

## Implementation phases

### Phase 1: settle contracts

- Confirm the package API and module ownership under
  `pfmsoft.eve_argus.market_history_new`.
- Characterize current date bounds, freshness, empty-response, replacement,
  rounding, and error behavior with tests.
- Decide response identity and daily-row provenance.
- Decide expiry-field, price-precision, retention, and revision semantics.
- Specify the new schema and database path without changing the legacy store.

**Exit criterion:** the new package has a distinct module name, database path,
and data contract. Existing consumers and legacy behavior remain unchanged.

### Phase 2: add typed storage

- Add a package-owned store that opens and closes its independent database
  from an explicit path.
- Implement typed reads and atomic response writes.
- Add the revision contract to the new schema.

**Exit criterion:** storage tests cover clean initialization, transaction
rollback, empty responses, replacement, and revision changes. Place new tests
under `tests/pfmsoft/eve_argus/market_history_new/`; keep legacy tests in
place.

### Phase 3: add ESI update operations

- Inject `EsiSource`; do not depend on the legacy `esi` package in new code.
- Implement freshness-aware single-pair updates and a finite per-region
  multi-pair operation.
- Preserve per-pair correlation and report fetch, validation, and storage
  failures explicitly.
- Let cancellation propagate. A completed pair may remain committed if a
  later pair fails or the batch is cancelled.

**Exit criterion:** tests use a fake `EsiSource` and verify request identity,
skips, successful writes, empty responses, per-pair failures, and cancellation
cleanup.

### Phase 4: add summary integration

- Adapt typed stored records to the maintained snippet.
- Verify parity for representative date windows, missing days, zero volume,
  and decimal rounding.
- Keep summary persistence and caching out of scope.

**Exit criterion:** the package exposes one tested summary path without a
second independently maintained algorithm.

### Phase 5: verify isolation

- Run focused package tests, existing market-history tests, Ruff, formatting,
  and type checks.
- Keep implementation changes within the new package and its focused tests.
  The legacy package, consumers, settings, and configured legacy database
  remain unchanged.
- Record consumer integration work for a separate plan; do not perform it
  here.

## Completion criteria

- `pfmsoft.eve_argus.market_history_new` has a documented, typed internal
  entry surface. Its temporary name can change during legacy cleanup.
- Storage and connection ownership are explicit.
- The package owns an independent schema and database path.
- New acquisition uses `esi_source`; it does not depend on the legacy `esi`
  package.
- Reads, writes, freshness, revisions, and per-pair outcomes have tested
  contracts.
- Summary calculation uses the maintained snippet through a small adapter.
- The previous market-history implementation and current consumers remain
  unchanged.
- The new package contains no imports or compatibility shims for the previous
  market-history implementation.
- No CLI, application, report, or calculation consumer is migrated by this
  plan.
