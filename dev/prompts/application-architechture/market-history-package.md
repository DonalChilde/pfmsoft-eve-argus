# Market history package architecture

## Status

**Implemented in isolation.** The new package and its focused tests are in
place. Do not update application, CLI, report, calculation, or other consumer
code as part of this work. Consumer migration requires a separate plan.

Validation completed:

- 371 focused tests passed for the new package, ESI source, static source,
  summary snippet, and legacy history queries.
- 225 additional legacy history and CLI tests passed.
- Ruff, format, and type checks passed for the new package and its tests.
- An offline wheel build succeeded and included the new SQLite schema.

The package may use the implemented `esi_source` package for ESI requests. It
uses the native static source to validate explicit region and type IDs before
requesting market history.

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
- validation of region IDs and published market type IDs against static data;
- the market-history database schema, connection lifecycle, transactions,
  reads, writes, and data revisions;
- freshness checks and updates through an injected `EsiSource`;
- one materialized rolling 10-day summary per region/type, generated from the
  stored history with the externally maintained market-history snippet;
- package-level errors and a small project-internal entry surface.

This plan does not:

- change consumers or their imports, including legacy imports from
  `pfmsoft.eve_argus.market_history`;
- migrate `application`, `fetch_esi`, CLI, reports, calculations, or
  `EveArgusResources`;
- add type selection, active-market discovery, progress rendering, or report
  behavior to this package;
- change application settings or the configured legacy database path;
- add a separate disposable summary cache; the rolling summary is stored with
  its source history and updated transactionally;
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
- The legacy `first_possible_date()` example maps a post-downtime receipt to
  the previous calendar date, matching the observed ESI response. Its
  implementation maps that instant to the downtime's calendar date, and no
  focused test covers this mapping.
- The typed ESI response has no explicit completeness watermark. The maximum
  returned history date is not a reliable watermark because inactive dates
  may be absent.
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
3. **Service** receives a store, an `ArgusSnapshot`, and an `EsiSource`. It
   validates IDs, checks freshness, fetches, converts, generates the rolling
   summary, and commits one response at a time.
4. **Summary adapter** converts stored daily records to the input expected by
   the maintained snippet, then attaches package-owned key, window, and
   provenance metadata to the result.

Candidate operations should cover:

- read one response's latest metadata and the effective daily records for a
  region/type pair;
- read a bounded inclusive date range in a documented order;
- update one pair if it is stale;
- update a finite set of type IDs for one region and return typed outcomes for
  every requested pair;
- read the current rolling 10-day summary for one region/type pair;
- calculate other explicit, normalized date windows on demand without storing
  them;
- explicitly prune eligible attempt records according to the retention policy.

Bulk package APIs should accept ordinary typed IDs or keys. They must not
require callers to generate ESI requests or provide an async request stream.
The service may consume `EsiSource.market_histories()` internally. Application
failure thresholds, region selection, progress events, and output remain
outside the package.

Allow only one update operation at a time for a market-history database.
Deduplicate repeated region/type pairs within an update before making requests.
For this implementation, assume Eve Argus runs in one process. Enforce the
single-update rule within that process, including across service instances
using the same database. Multi-process coordination is future roadmap work;
do not claim this implementation provides it. Reject a concurrent update
immediately with a clear error rather than queueing it. Release the update
lock when the operation completes, fails, or is cancelled. Reads remain
available while an update runs. One update may make multiple ESI requests
concurrently.

The package must not construct `EveLink`, read credentials, or accept ESI
compatibility-date overrides. `esi_source` owns those policies. Preserve
`received_at` and `expires_at` as UTC ISO datetime strings and use
`Whenever.Instant` for time comparisons.

## Check state

Keep a current check record for each region/type pair, separate from daily
history and summary rows. It must distinguish an unchecked pair from a
successful empty response and from a failed request. The record should make
the latest attempt visible without overwriting metadata for the last
successful response.

| Information                                    | Meaning                                                                                  |
| ---------------------------------------------- | ---------------------------------------------------------------------------------------- |
| `region_id`, `type_id`                         | The pair checked; together they identify the record.                                     |
| Latest attempt outcome and time                | Whether the attempt succeeded or failed, and when it completed.                          |
| Latest error message                           | Nullable text describing a failure; clear it after a successful attempt.                 |
| Latest HTTP status                             | Nullable status code, when a response provides one.                                      |
| Last successful `received_at` and `expires_at` | Source timestamps used to determine freshness; absent until the first accepted response. |
| Last successful record count                   | Number of daily records in the response; zero means ESI returned an empty list.          |

With no check record, the pair has not been attempted. A failed first attempt
has no last successful response. A successful response with a zero count is
checked and empty; it is not the same as a timeout, validation error, or
HTTP error. A later failed attempt must not erase the last
successful response, its history, its summary, or its freshness metadata.
Freshness is separate from the latest outcome: a successful empty response can
be fresh or stale.

Store an error message only when it is available and the attempt can be
correlated with the pair. Keep the error useful to callers without storing
credentials or sensitive request details. Do not treat a static-data pre-check
skip as an ESI failure.

For an Eve Link failure, extract the available HTTP status, message, and
sanitized server error from the raw result's structured error. Handle absent
fields, including `msgspec.UNSET`. Do not rely only on `str(EsiRequestError)`:
it does not include those details. For other source or validation errors,
report their useful exception text. Never store unsanitized request data.

A successful market-history response must include `expires_at`. Although
`esi_source` permits a missing expiry, the market-history package treats it as
an update error. Report the error and retain the prior successful response,
history, summary, and freshness metadata. Do not invent an expiry or accept
the response as immediately stale.

Eve Link handles its supported retry scenarios. Eve Argus must report update
errors to the caller rather than adding an automatic retry loop. The caller
can request another update; a CLI user can rerun the command after reviewing
the error. A retry of a failed pair must remain possible even when an earlier
successful response is still fresh. Do not discard that earlier data.

Eve Link caches successful requests, which can reduce the cost of rerunning
a request set. Repeated 404 responses can still be costly and may require
user action, such as correcting the requested IDs. Report the status and
error message when available; do not silently retry or permanently suppress
the pair. Do not assume that a 404 provides an expiry timestamp.

Keep an attempt history for 30 days. An explicit maintenance operation may
prune attempt records older than 30 days; reads must not prune them. Retain the
latest attempt and last successful response metadata for each pair regardless
of age. Retain attempts referenced by daily records for as long as those
references exist. Pruning must not delete daily history or summaries. Revisit
the 30-day period after measuring the volume of attempts.

## Persistence and consistency contract

Before defining the new schema, settle the following contracts:

- Keep a successful response's metadata even when its history list is empty.
  An empty response is valid source state and still has freshness information.
- Before accepting a response, reject non-finite or negative daily prices,
  negative volumes or order counts, and duplicate dates. Zero prices, volume,
  and order counts are allowed. Record a correlated validation error as a
  failed attempt; do not change the last successful data or its freshness.
- Write response metadata, daily-record changes, and the affected
  region/type data revision in one transaction. Generate and write the rolling
  summary in that same transaction. A failed validation, summary calculation,
  or write must not advance freshness or revision state.
- Store one current rolling summary per region/type pair. Record its actual
  inclusive date window and the summary algorithm version. Replace the prior
  summary on every successful source update.
- Give each attempt a database-generated ID. A successful response uses its
  attempt's ID as its response identity. Keep response metadata and the
  latest effective daily row for each date; do not require a complete
  immutable snapshot of each response.
- Merge each successful response into the stored daily history: insert new
  dates and update matching dates with the returned values. Set each returned
  row's provenance to that successful attempt, even if its values did not
  change. Retain dates absent from the response and their existing provenance,
  including when the response is empty. Do not infer that an omitted date was
  deleted or corrected. Revisit this rule if ESI establishes that responses
  replace an authoritative date range.
- Use ESI expiry for freshness. Do not add a separate Argus expiry field.
- Store daily prices as SQLite `REAL` values without first rounding to cents.
  Preserve the Python float values provided by `esi_source` across the
  database round trip. This does not guarantee preservation of the original
  JSON number's exact decimal representation, because `esi_source` already
  converts prices to floats.
- Update existing daily rows when new data supplies the same date; do not keep
  superseded daily values as separate records. Expiry controls refresh
  eligibility; it does not by itself authorize deleting historical data.

Maintain a monotonic revision for each region/type pair. Advance it in the
same transaction when the effective daily data changes, including corrections
and deletions. A change to a row's provenance alone does not advance the data
revision. Rebuild the materialized summary after every successful source update,
even when the daily data is unchanged, because the source timestamp can move the
rolling window. If a separate cache is added later, its key must include this
data revision, the normalized date window, model/algorithm versions, and every
other result-affecting option.

The new schema does not need to preserve the legacy tables or reader/writer
contracts. Test it from a clean database. If eventual data migration is
needed, design and test it as part of the later cutover plan rather than
coupling it to the isolated package.

## Static data queries

The service must validate region IDs against static regions and type IDs
against published types with a market group before it sends an ESI request.
Report invalid IDs as skipped rather than ESI failures. Report static-source
errors rather than treating them as invalid IDs. These queries belong to the
public `ArgusSnapshot` API:

| Query                                                      | Returns                      | Rule                            | This step  |
| ---------------------------------------------------------- | ---------------------------- | ------------------------------- | ---------- |
| `market_type_ids(published=True)`                          | Set of type IDs              | `market_group_id` is present    | Add        |
| `type_names(type_ids=None, published=True, language=None)` | Names keyed by type ID       | All types, or the requested IDs | Add        |
| `groups(published=True, language=None)`                    | Group records keyed by ID    | All groups                      | Add filter |
| `categories(published=True, language=None)`                | Category records keyed by ID | All categories                  | Add filter |

**Status: completed.** The queries in this table are implemented and tested.
`market_type_ids()` returns only IDs, so it has no language argument.

`published_type_ids()` and `types(published=True, language=None)` already
existed. Queries that return type IDs, including `market_group_type_ids()` and
`market_group_memberships()`, use sets. Code that writes output sorts the IDs.

The `published` filter has these values:

- `True` returns only published records.
- `False` returns only records where `published` is false.
- `None` applies no publication filter.

These queries default to `True`. Records with no `published` value appear only
with `None`. `type_names()` omits IDs that are unknown or excluded by the filter.

### Publication defaults

**Status: completed.** `types()`, `groups()`, and `categories()` now default to
`True`.

Callers that look up a referenced ID pass `published=None`, because a record may
refer to an unpublished one. The application commands and
[type export](../../../src/pfmsoft/eve_argus/cli/export/types.py) do this, so
their output is unchanged.

ESI errors must still be handled because static data can be older than the
game. Define how the service receives the static source and reports validation
results as part of the package API.

## Summary contract

Use the externally maintained market-history summary snippet as the algorithm
source for the rolling summary. Do not copy its calculation into another
implementation. Keep conversion, metadata adaptation, and persistence in the
new package.

The package must persist one rolling 10-day summary per region/type in the
same database as its history rows. The window ends on the day before the
latest downtime at or before the source response's `received_at`. Downtime is
11:00 UTC for this rule; a response received exactly at 11:00 uses that day's
downtime. Generate and store the summary in the same transaction as the
accepted response and daily history updates. Other requested windows may be
calculated on demand but are not materialized in the first implementation.

A response received shortly after 11:00 might arrive before the newest
history is available. The rule does not guarantee completeness at that time;
the summary can mark the newest day missing. Do not infer completion from the
latest returned date or add an automatic retry or a delay.

Only a successful request and accepted response update the stored summary.
Reading it must not shift its window or regenerate it as time passes. Return
its actual window and source expiry so callers can tell which period it covers
and whether the underlying response is fresh.

Before calling the snippet, check whether there are records to summarize. For
an empty input, Eve Argus constructs a typed all-missing summary instead:
`missing` is the number of dates in the window, price and volume fields are
zero, and the order count is zero. Set `start` to the newest date and `end` to
the oldest. Attach the same key, window, and source metadata as for other
summaries. Do not change the externally maintained snippet for this case.
Consumers must not interpret zero prices in an all-missing summary as observed
prices.

An empty ESI response does not remove previously stored daily rows. Generate
the summary from the retained rows in the window, or use an all-missing
summary if none are available. An empty response after one with data is
unlikely because a typical response covers more than a year, but must still
be handled.

The package must document and test:

- inclusive ISO-date windows and the requested order of returned records;
- summary `start` as the newest requested date and `end` as the oldest;
- daily price round trips without rounding to cents before calculation;
- missing-day behavior and zero-volume behavior;
- the snippet's two-decimal rounding;
- how the package adds region, type, and source metadata to the summary;
- behavior when the requested window has no source records;
- atomic replacement of the stored summary when its window or source data
  changes.

Compare the existing package calculation with the maintained snippet before
removing or replacing any implementation. The legacy schema's summary table is
currently unused; the new package defines its own summary schema. A successful
empty response must not become an update failure just because there are no
records to summarize. Do not add a separate cache in the first implementation
slice.

## Proposed package API

This is a proposed project-internal API, not an implemented interface. Names
may change during review. Public models should be typed, frozen, slotted
dataclasses. Methods that use an open store fail explicitly if it is closed.

```python
@dataclass(frozen=True, slots=True, kw_only=True)
class HistoryKey:
    region_id: int
    type_id: int


class HistoryStore:
    def __init__(self, *, database: Path) -> None: ...
    def __enter__(self) -> Self: ...
    def __exit__(self, exc_type: object, exc: object, tb: object) -> None: ...

    def ensure_open(self) -> None: ...
    def check(self, *, key: HistoryKey) -> CheckState | None: ...
    def attempts(self, *, key: HistoryKey) -> tuple[Attempt, ...]: ...
    def history(
        self, *, key: HistoryKey, oldest: date, newest: date
    ) -> tuple[HistoryDay, ...]: ...
    def rolling_summary(self, *, key: HistoryKey) -> HistorySummary | None: ...
    def calculate_summary(
        self, *, key: HistoryKey, oldest: date, newest: date
    ) -> HistorySummary | None: ...
    def prune_attempts(self, *, now: Instant) -> int: ...
    def accept_response(
        self, *, response: MarketHistoryResponse, completed_at: Instant,
        http_status: int | None
    ) -> None: ...
    def record_failure(
        self, *, key: HistoryKey, completed_at: Instant, error_message: str,
        http_status: int | None
    ) -> None: ...


class HistoryService:
    def __init__(
        self, *, store: HistoryStore, static: ArgusSnapshot, esi: EsiSource,
        clock: Callable[[], Instant] = Instant.now
    ) -> None: ...

    async def update(self, *, key: HistoryKey) -> UpdateResult: ...
    async def update_region(
        self, *, region_id: int, type_ids: Collection[int]
    ) -> BatchUpdateReport: ...
```

`HistoryStore` owns and closes its database resources. The caller opens and
owns the static snapshot and ESI source. The service reads static IDs from
the snapshot before starting ESI requests; it does not close either dependency.
An injected clock should make freshness, attempt timestamps, and pruning
testable. Use the same database identity for the process-local update gate
across service instances, including equivalent paths.

| Model               | Proposed fields                                                                                                                                                      |
| ------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Attempt`           | ID, key, completion time, outcome, optional HTTP status and error; receipt, expiry, and record count for an accepted response.                                       |
| `CheckState`        | Key, latest attempt, optional last successful attempt, and data revision.                                                                                            |
| `HistoryDay`        | Key, date, three float prices, volume, order count, and source attempt ID.                                                                                           |
| `HistorySummary`    | Key, start and end dates, missing count, decimal price and volume metrics, order count, source attempt ID, receipt and expiry, data revision, and algorithm version. |
| `UpdateResult`      | Key, outcome, optional reason, and optional HTTP status.                                                                                                             |
| `BatchUpdateReport` | Per-pair results for the distinct requested type IDs.                                                                                                                |

The methods have these contracts:

- `check()` returns `None` when no attempt was recorded. Otherwise it returns
  the latest attempt, the last accepted response if any, and the data
  revision. Freshness is derived from the accepted response's expiry.
- `attempts()` returns retained attempts newest first. Attempts include their
  ID, completion time, outcome, available HTTP status and error text. Accepted
  attempts also include response receipt, expiry, and record count. An
  attempt's completion time is separate from the source receipt time, which
  can be older when Eve Link supplies a cached result.
- `history()` returns effective daily rows in ascending date order for an
  inclusive range. An empty tuple alone does not distinguish an unchecked pair
  from a checked empty result; use `check()` for that distinction. Reject an
  inverted range.
- `rolling_summary()` returns the stored summary or `None` if there has been
  no accepted response. It returns the actual window, source timestamps,
  revision, and algorithm version; reading it does not update it.
- `calculate_summary()` calculates an inclusive consecutive date window
  without persisting it. Return `None` if there has been no accepted response;
  otherwise construct an all-missing summary when the window has no rows.
  Reject an inverted range. Its source metadata describes the last accepted
  response, not a new request.
- `prune_attempts()` removes only attempts older than 30 days that are not
  needed by the latest check, last successful response, daily-row provenance,
  or stored summary. Return the number removed. The operation must not change
  history, summaries, or revisions.
- `accept_response()` validates and atomically writes an accepted response,
  merged rows, revision, and summary. `record_failure()` records a correlated
  failed attempt without changing successful data. The service validates
  static IDs before calling these storage operations.
- `update()` and `update_region()` validate against static regions and
  `market_type_ids(published=True)` before requesting ESI. Deduplicate type
  IDs. A normally completed batch produces one result for each distinct
  requested pair, not one per repeated input. Invalid IDs are skipped without
  recording an ESI attempt. A static-source failure is an error, not an
  invalid-ID result.
- An update result identifies the pair and reports `updated`, `fresh`,
  `invalid`, or `failed`, with an error or reason where applicable. A last
  failed attempt permits a later update to retry even if the previous
  successful response is fresh. A `fresh` skip makes no ESI request and
  creates no attempt.
- Track the pairs submitted to ESI and reconcile each result with the pending
  set before persisting it. Reject results with missing or malformed
  correlation, an unexpected region/type pair, or a duplicate pair. Do not
  guess or persist an uncorrelated result as another pair's failure. If the
  stream ends with pairs still pending, report those missing results.
  Correlation errors report completed outcomes and unresolved pairs, and
  preserve previously committed results. A terminal source error must likewise
  expose completed outcomes and unresolved pairs. Cancellation propagates;
  results already committed remain available.
- The process-local update gate rejects overlapping updates for the same
  database. Acquire and release it around the whole update, including
  validation and network requests. Do not hold a SQLite write transaction
  open while awaiting ESI. A conflict raises an explicit package error.

## Proposed SQLite schema

This schema is a proposal for the independent database, not a migration of
the legacy database. The caller supplies the path; tests use an isolated
temporary database. Enable foreign keys for every connection.

Initialize only a new database or an existing database verified to be empty.
Set a package-specific SQLite `application_id` and schema `user_version` as
part of initialization. Inspect an existing database without modifying it
before initialization. Reject non-empty unrecognized databases, including the
unversioned legacy market-history database, as well as databases with an
incompatible application ID or schema version. Do not add tables, change
pragmas, or otherwise modify a rejected database. Test rejection against
legacy and unrelated database fixtures and verify they remain unchanged.

```sql
CREATE TABLE history_attempt (
    attempt_id INTEGER PRIMARY KEY AUTOINCREMENT,
    region_id INTEGER NOT NULL,
    type_id INTEGER NOT NULL,
    completed_at TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('success', 'failure')),
    http_status INTEGER,
    error_message TEXT,
    received_at TEXT,
    expires_at TEXT,
    record_count INTEGER,
    UNIQUE (attempt_id, region_id, type_id),
    CHECK (
        (outcome = 'success' AND received_at IS NOT NULL
         AND expires_at IS NOT NULL AND record_count IS NOT NULL
         AND record_count >= 0 AND error_message IS NULL)
        OR
        (outcome = 'failure' AND record_count IS NULL)
    )
);

CREATE TABLE history_check (
    region_id INTEGER NOT NULL,
    type_id INTEGER NOT NULL,
    latest_attempt_id INTEGER NOT NULL,
    last_success_id INTEGER,
    data_revision INTEGER NOT NULL DEFAULT 0 CHECK (data_revision >= 0),
    PRIMARY KEY (region_id, type_id),
    FOREIGN KEY (latest_attempt_id, region_id, type_id)
        REFERENCES history_attempt (attempt_id, region_id, type_id),
    FOREIGN KEY (last_success_id, region_id, type_id)
        REFERENCES history_attempt (attempt_id, region_id, type_id)
);

CREATE TABLE history_day (
    region_id INTEGER NOT NULL,
    type_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    average REAL NOT NULL,
    highest REAL NOT NULL,
    lowest REAL NOT NULL,
    volume INTEGER NOT NULL,
    order_count INTEGER NOT NULL,
    source_attempt_id INTEGER NOT NULL,
    PRIMARY KEY (region_id, type_id, day),
    FOREIGN KEY (region_id, type_id)
        REFERENCES history_check (region_id, type_id),
    FOREIGN KEY (source_attempt_id, region_id, type_id)
        REFERENCES history_attempt (attempt_id, region_id, type_id)
);

CREATE TABLE history_summary (
    region_id INTEGER NOT NULL,
    type_id INTEGER NOT NULL,
    source_attempt_id INTEGER NOT NULL,
    data_revision INTEGER NOT NULL CHECK (data_revision >= 0),
    algorithm_version TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    missing INTEGER NOT NULL CHECK (missing BETWEEN 0 AND 10),
    highest TEXT NOT NULL,
    average TEXT NOT NULL,
    lowest TEXT NOT NULL,
    order_count INTEGER NOT NULL,
    volume TEXT NOT NULL,
    PRIMARY KEY (region_id, type_id),
    FOREIGN KEY (region_id, type_id)
        REFERENCES history_check (region_id, type_id),
    FOREIGN KEY (source_attempt_id, region_id, type_id)
        REFERENCES history_attempt (attempt_id, region_id, type_id)
);

CREATE INDEX history_attempt_pair_time
    ON history_attempt (region_id, type_id, completed_at, attempt_id);
CREATE INDEX history_attempt_completed ON history_attempt (completed_at);
```

Dates are ISO calendar dates. Timestamps are UTC ISO strings normalized to a
single fixed-precision representation before storage, so ordering and pruning
are consistent. Summary prices and volume are decimal strings, preserving the
snippet's decimal results without converting them back to binary floats.
`start_date` is the newest day and `end_date` the oldest, matching the snippet.
The stored summary's source attempt supplies its receipt and expiry timestamps.
Its data revision is the revision used to calculate it.

The foreign keys associate attempts with the correct pair. The store must also
validate that `last_success_id`, daily provenance, and summary provenance refer
to successful attempts, and that the summary has the expected ten-day window.
The latest attempt and last successful response may be different attempts. A
failure on the first attempt creates a check with no last success, daily rows,
or summary. A skipped pre-check creates no attempt or check.

For an accepted response, insert its attempt, update the check, merge daily
rows, advance the revision if values changed, and replace the summary in one
transaction. For a failed response or validation, record the failed attempt
and update only the latest-attempt reference in a separate transaction.
Preserve the previous success and its data. If a database failure prevents
recording the attempt itself, report that failure explicitly; do not claim the
attempt was persisted. Do not claim atomicity across different pairs in a
batch.

## Implementation phases

### Phase 1: settle contracts

- Confirm the package API and module ownership under
  `pfmsoft.eve_argus.market_history_new`.
- Confirm the single rolling 10-day materialized summary contract, including
  the package-owned all-missing summary for an empty input.
- Treat the observed ESI sample below as the accepted evidence for the
  market-history date rule. It does not establish that the newest day is
  available at the instant downtime starts.
- With no explicit ESI completeness watermark, end a “most-recent” summary
  window on the day before the latest downtime at or before `received_at`.
  For a 10-day summary, calculate ten calendar dates ending there. Do not
  infer completeness from the maximum returned date because inactive dates
  may be absent.
- Characterize the before-, at-, and after-downtime date calculation in tests.
  Also characterize freshness, empty-response, replacement, rounding, and
  error behavior. The legacy `first_possible_date()` implementation is not
  authoritative because it disagrees with the accepted date rule.
- Confirm response identity, daily-row provenance, and attempt retention
  against the schema.
- Confirm expiry-field, price-precision, retention, and revision semantics
  against the schema.
- Review the proposed API and schema, including the caller-supplied database
  path, without changing the legacy store.

**Exit criterion:** the new package has a distinct module name, database path,
and data contract. Existing consumers and legacy behavior remain unchanged.

#### Observed ESI sample

- Request: ESI `GET /latest/markets/10000002/history/` for The Forge
  (`region_id=10000002`) and Tritanium (`type_id=34`), with
  `datasource=tranquility` and compatibility date `2026-11-19`.
- The request started at `2026-12-30T14:00:08.244316Z` and completed at
  `2026-12-30T14:00:08.902850Z`, after the reported 11:00 UTC downtime. The
  ESI `Date` header was `2026-12-30T14:00:08Z`.
- The successful response contained 424 daily records, from `2025-11-01`
  through `2026-12-29`. Its newest history date was the day before downtime.
- ESI reported `Last-Modified: 2026-12-30T11:03:17Z` and
  `Expires: 2026-12-31T11:05:00Z`. The response also included
  `Cache-Control: public` and ETag
  `W/"4067785c169691768a43c02457f35ee088cd5f03e3f4e53cc0ce6f32"`.

This observation is accepted as evidence for the package's current
summary-window date rule. It does not prove that the newest day is available
at 11:00 UTC; the observed `Last-Modified` was after 11:00. Boundary tests
must verify the chosen rule before, at, and after downtime.

### Phase 2: add typed storage

- Add a package-owned store that opens and closes its independent database
  from an explicit path.
- Implement typed reads and transaction primitives for response, daily-row,
  revision, and summary writes. Permit summary generation from merged rows in
  the same transaction.
- Add the revision contract to the new schema.

**Exit criterion:** storage tests cover clean initialization, transaction
rollback, empty responses, replacement, summary writes, revision changes, and
rejection of foreign databases. Tests may supply fixture summaries; do not add
a placeholder calculation to production. Place new tests under
`tests/pfmsoft/eve_argus/market_history_new/`; keep legacy tests in place.

### Phase 3: add summary integration

- Adapt typed stored records to the maintained snippet.
- Verify parity for representative date windows, missing days, zero volume,
  and decimal rounding.
- Generate summaries from merged rows and verify transactional replacement
  and the selected empty-window behavior. Keep separate summary caching out
  of scope.

**Exit criterion:** the stored rolling summary is reproducible from the
history rows and maintained snippet, and updates atomically with its source
data.

### Phase 4: add ESI update operations

- Inject `EsiSource`; do not depend on the legacy `esi` package in new code.
- Implement freshness-aware single-pair updates and a finite per-region
  multi-pair operation.
- Generate and store the rolling summary in the same transaction as each
  successful response and its daily records.
- Reconcile all results against pending pairs. Report missing, duplicate,
  unexpected, and uncorrelated results, and preserve completed outcomes.
- Validate daily prices, counts, and dates before persisting a response.
- Report available sanitized ESI error details and fetch, validation, and
  storage failures explicitly.
- Let cancellation propagate. A completed pair may remain committed if a
  later pair fails or the batch is cancelled.

**Exit criterion:** tests use a fake `EsiSource` and verify request identity,
skips, successful writes, empty responses, numeric validation, error details,
result reconciliation, per-pair failures, and cancellation cleanup.

### Phase 5: verify isolation

- Run focused package tests, existing market-history tests, Ruff, formatting,
  and type checks.
- Keep implementation changes within the new package, the static query
  additions listed above, and their focused tests.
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
- One rolling 10-day summary per region/type is stored in the same database
  and updated atomically with its source history.
- Summary calculation uses the maintained snippet through a small adapter;
  other windows are calculated on demand.
- The previous market-history implementation and current consumers remain
  unchanged.
- The new package contains no imports or compatibility shims for the previous
  market-history implementation.
- No CLI, application, report, or calculation consumer is migrated by this
  plan.
