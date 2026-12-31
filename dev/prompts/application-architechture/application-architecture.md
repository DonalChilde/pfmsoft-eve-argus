# Application architecture and code boundaries

## Status: active

This is the **parent plan**. The overall architecture refactor is partially
implemented; completing a child plan does not complete every capability below.

**Completed and validated:**

- Native static storage and the breaking static caller cutover.
- The standalone ESI source package, with one pinned compatibility date.
- The independent market-history package and `fetch market-history` cutover.
- Native static reads for maintained reports, exports, and fetch selection.

**Remaining:**

- Migrate remaining legacy history readers and reports to the new history store.
- Plan and implement ESI source integration for other acquisition workflows.
- Implement the proposed independent market-order, character, and corporation
  storage boundaries. The market-orders child plan is in progress; its package
  and later database-setting integration are not implemented.
- Settle remaining curated entry surfaces, revisions, retention, and any
  separately justified summary caches.

The latest static-cutover validation passed 1,625 maintained tests, with 35
existing order-summary deprecation warnings. This is a completed validation
record, not evidence that the remaining architecture work is implemented.
See the [plan overview](./readme.md) for child-plan scope and progress.

## Static-data development handoff

The [static-data plan](./eve-argus-static-data.md#status) records the completed
native cutover, validation, and current lifecycle contract. Its older restart
handoff and migration progress are historical. Do not restart completed slices
or restore removed legacy interfaces. Its approved decisions take precedence
over provisional static designs below.

The native static package implements direct manifest-linked imports, schema
checks, generation publication, typed snapshots and reads for its currently
supported datasets. Market paths and published type memberships are stored or
queried from the Argus release. All maintained static consumers now use this
boundary. Legacy lifecycle commands, static-source selectors, source and model
adapters, snapshots, and derived-data cache ownership have been removed.
Static cutover does not migrate market-history data or its remaining readers.

## ESI source package progress

The standalone `esi_source` package is implemented and tested in isolation. It
provides typed request builders, raw and streaming fetch methods, typed
response conversion and a one-stop universe-name aggregate. It pins
`ESI_COMPATIBILITY_DATE` to `2026-11-19`. Market-history fetching and active-type
discovery now use it. Optional progress reporting and explicit observer errors
were added during that integration. Other acquisition workflows still need
separately reviewed integration work. See the
[ESI source plan](./esi-source-package.md) for its contract and validation
results.

`eve-link` does not expose response schema metadata for these fetch results.
The ESI package therefore reports typed response-validation errors but does
not claim to detect or report runtime schema changes.

## Market-history package plan

The [market-history package plan](./market-history-package.md) records the
completed isolated package and its subsequent CLI cutover. The temporary
`market_history_new` package uses `esi_source`, native static validation, and
the independent `market-history-new-db.sqlite` database. It stores one rolling
10-day summary per region/type and updates that summary with its source rows
in one transaction.

`fetch market-history` now writes only to the new store and holds one native
static snapshot through selection, service validation, and ESI requests.
Remaining reports still read the legacy history store and do not see these
updates. Keep the legacy history database until those consumers are migrated;
do not add dual writes or compatibility shims.

## Market-orders package plan

The [market-orders package plan](./market-orders-package.md) is in progress.
Develop the new package in isolation from consumers, using `esi_source` and an
independent database. Breaking APIs and schema are allowed; do not migrate
consumers, wire application settings, or modify existing databases in that phase.

Approved decisions are latest-success-only regional retention, preservation of
that success after failed refreshes, and snippet summary semantics with
deterministic ties and a zero-volume guard. Indexed, scoped reads feeding the
snippet are the recommended baseline. SQL aggregation and a revision-keyed
`diskcache-oxide` cache remain candidates subject to correctness and representative
400,000-plus-order measurements, not implemented or approved backends.

## Proposed areas of responsibility

The proposed structure treats each area below as a Python package or
capability with a small project-internal public surface. The `static` and
`esi_source` packages now provide concrete source boundaries; names for the
other areas remain working names. A final refactor may retain established
package names where renaming would add churn without improving boundaries.

An area owns the behavior named below, but it does not necessarily own a
separate physical database. Package boundaries express domain and API
ownership; database boundaries must also meet transaction, migration, query and
operational requirements.

Divide package code into separate related modules where the split makes
ownership clear. Do not split code only to match a package-name pattern.

### Static data

Owns Argus's supported view of EVE static data and hides source and legacy
static-data internals from other Argus capabilities. The native `static`
package implements the import, publication and typed-read boundary for its ten
supported datasets. The maintained static caller migration is complete.

Responsibilities:

- expose a narrow lifecycle facade for manifest-linked SDE sources;
- read or stage only the datasets supported by Argus;
- compare supported schema expectations with a candidate release before
  import or publication;
- validate and convert source records into Argus static-data models;
- derive known static relationships during import, including complete market
  paths;
- expose published type IDs through a convenience query over `types.published`;
- own the Eve-Argus static database;
- publish release-pinned reads and Argus-owned static-derived data as one
  coherent lifecycle;
- return localized values through an explicit query language rather than
  silently discarding available translations.

The public `static` package now exposes direct source/download, schema
preflight, import, generation lifecycle, validation/recovery, and
release-pinned snapshot operations. Snapshots return Argus models and include
market-path and published-type access. See the static-data plan for the exact
public API and completed caller migration.

Store the full localized source values in the mirror when localization is
available. Argus-facing models may expose a selected language and preserve a
deterministic fallback. This avoids coupling the storage decision to one
caller's language. Frozen dataclasses and frozen `msgspec.Struct` values should
be benchmarked for conversion, query ergonomics, serialization and cache use
before selecting one representation; one type style is not required for every
static record.

Schema compatibility is implemented by the Argus static package. It retains
official dataset schemas and checks the supported schemas before importing or
publishing a release. Source and active-release preflight are available; the
static-data plan documents the current changelog and remote-preflight limits.

Each imported static-data generation uses its own database. Keep the active
generation usable until a candidate passes validation and publication checks.
Retain verified generations for explicit rollback; do not use an unchecked
read-through fallback to Eve-SD or a legacy snapshot.

Argus models must support the complete record for each supported static
dataset. Preserve the full source record rather than copying only fields that
are needed today. Compare upstream SDE schemas for each dataset with the current
Argus record model to detect schema changes before importing or publishing a
release.

Known derived data belongs in the static-data package. Calculate relationships
from static source records during static-dataset import. For example, Argus
should precompute complete market paths. Published type IDs come from a
convenience query over `types.published`, not a separate materialized dataset.
Consumers can use those IDs to filter other records.

These values are static-derived data, not disposable market-calculation
caches. Store and query them with the Argus static release. The native
market-path API does not use a separate derived-data cache. The obsolete legacy
market-group cache and its dynamic-database coordination have been removed.

Do not repeat the same derivation in reports or other consumers. Consumers
must use the static-data package and snapshot API for known static
relationships.

### ESI source

Owns acquisition and conversion of EVE ESI responses through `eve-link`. It
does not own durable persistence. The standalone `esi_source` package now
implements this boundary. Market-history acquisition uses it; integration of
other acquisition workflows remains separate.

Responsibilities:

- build typed `EsiRequest` values using one pinned compatibility date;
- execute requests through an injected `EveLink` and preserve raw results,
  correlation and receipt/expiry metadata;
- stream batch results and expose endpoint-specific one-stop operations;
- validate successful response data with msgspec and return typed Argus
  response models;
- report request, correlation and response-validation failures explicitly,
  without persisting data.

The implemented API includes `requests.*`, `EsiSource.fetch_raw`,
`EsiSource.fetch_many`, endpoint convenience methods and `responses.*`.
Universe-name request chunking is private to its one-stop aggregate.

Common wire/provenance types belong here. Dataset-specific domain types should
move to the owning capability when they carry business semantics. Schema
comparison machinery belongs in `eve-link` if it becomes generally useful to
other family applications. For now, Argus pins one schema compatibility date
and updates its models when that date changes.

### Market history

Owns durable regional/day history, scoped queries, source revisions and
history-summary behavior.

Responsibilities:

- persist validated history responses and daily records;
- handle replacement and backfill without losing source provenance;
- expose latest, scoped and response reads through typed query objects;
- advance a region/type revision transactionally with source mutations;
- store one rolling 10-day summary per region/type with each successful
  history update, using the maintained market-history snippet;
- calculate other normalized date windows on demand without storing them;
- define retention and missing-day behavior.

Market history is low volatility and currently benefits from an independent
SQLite database because its retention, backfill and schema lifecycle differ
from other dynamic snapshots. Market history must have its own physical
database. The rolling summary is a rebuildable materialized result, not a
separate cache. Store it in the same database and transaction as the history
rows. Use the maintained snippet as its calculation source; calculate other
windows on demand.

### Market orders

Owns volatile regional order snapshots, scoped queries, source revisions and
order-summary behavior.

Responsibilities:

- persist each validated regional response with immutable provenance;
- replace or identify the active usable response explicitly;
- expose region, system, location, type and buy/sell reads;
- retain only the latest successful regional snapshot while allowing pinned
  readers to finish against their prior view;
- calculate, optionally cache and invalidate scoped order summaries;
- advance a response/source revision atomically with writes and replacements.

Market orders can be refreshed as frequently as ESI permits. Expiry and failed
refreshes must not delete the current successful snapshot. A successful
replacement removes the prior snapshot atomically; long-lived readers may keep
its old WAL pages alive until they close. The market-orders child plan refines
this retention decision and the remaining lifecycle contracts.

Market orders must have their own physical database. Keep their database
separate from market history and from character, corporation and universe
snapshots.

Use the maintained summary snippet as the initial calculation source. Compare
SQL or hybrid candidates against the same result contract when measurements
justify them; do not implement two maintained algorithms by default. Any
alternative must prove exact snippet parity before adoption. Add caching only
when measured repetition within a revision justifies it.

### Character data

Owns typed, character-scoped Argus snapshots and their source revisions.
Initial and future datasets include:

- attributes and skills;
- inventory/assets;
- blueprints;
- industry jobs;
- names and other character-owned reference data.

Responsibilities include fetching through the ESI source capability, durable
validated storage, latest/scoped queries, retention and character/corporation
identity. Credentials and token material remain owned by eve-auth/eve-link and
do not move into this capability.

Character data must have its own physical database. Keep character snapshots,
retention, migrations and revisions separate from market and corporation data.

### Corporation data

Owns typed, corporation-scoped Argus snapshots and their source revisions.
Initial and future datasets include:

- members and roles;
- inventory/assets;
- blueprints;
- industry jobs;
- corporation names and other corporation-owned reference data.

Corporation operations require explicit character and credential identity at
the source boundary but should persist only the provenance needed to explain
the data. Corporation data must have its own physical database. Keep
corporation snapshots, retention, migrations and revisions separate from
character and market data.

### Additional responsibility areas

The existing and planned code also requires these boundaries:

- **Industry and market calculations:** pure calculations over typed static,
  history and order inputs. They do not own source acquisition or output.
- **Static-derived data:** relationships and indexes calculated by the static
  data package from one pinned static release. This includes known market
  paths; published type IDs are queried from the stored type records.
- **Report collection:** typed orchestration of stores and calculations into
  report results, without rendering or files.
- **Presentation and export:** terminal, JSON, CSV, Markdown, HTML and file
  adapters over typed results.
- **Universe snapshots:** prices, industry system indices and other small
  non-character/corporation ESI datasets need a defined store and freshness
  owner rather than becoming miscellaneous dynamic tables.
- **Identity/name resolution:** caching or querying character, corporation,
  type and location names should expose one typed capability with provenance.
- **Application workflows:** fetch/update, select, validate and collect
  operations that coordinate the areas above without implementing their
  storage or domain algorithms.
- **Configuration, logging and lifecycle:** settings resolution, explicit
  initialization, resource scopes and diagnostics cross all areas and should
  remain a small infrastructure boundary.

## Proposed public surface by area

| Area               | Supported callers may use                                                              | Area owns                                                              | Must not depend on                                                |
| ------------------ | -------------------------------------------------------------------------------------- | ---------------------------------------------------------------------- | ----------------------------------------------------------------- |
| Static data        | initialize/import/activate, schema report, pinned snapshot, typed records and derived lookups | Eve-Argus static database, release consistency and source contract | report rendering, CLI, raw `eve-sd` internals escaping the facade |
| ESI source         | typed requests, raw/streamed results, converted responses                              | `eve-link` execution and Argus response conversion                     | durable Argus storage, schema reports, report formatting          |
| Market history     | update/store response, latest/scoped records, source revision, history summary         | history schema, retention, backfills and calculations                  | direct HTTP transport, report files                               |
| Market orders      | store response, latest/scoped orders, source revision, order summary                   | order schema, replacement, retention and calculations                  | ESI execution, report files                                       |
| Characters         | latest/scoped character snapshots and queries                                          | character datasets, revisions and validation                           | credentials/tokens, corporation-owned policy                      |
| Corporations       | latest/scoped corporation snapshots and queries                                        | corporation datasets, revisions and validation                         | credentials/tokens, character-owned policy                        |
| Universe snapshots | latest prices/industry/universe data and revisions                                     | global ESI datasets and their freshness                                | market report-specific shaping                                    |
| Calculations       | `calculate_*` over typed inputs                                                        | domain algorithms and invariants                                       | settings paths, ESI clients, persistence                          |
| Report collection  | `collect_*` returning typed reports/events                                             | source coordination and report provenance                              | terminal progress, filenames and output serialization             |
| Presentation       | render, preflight and write                                                            | terminal/file/HTTP representation                                      | source acquisition and authoritative mutation                     |

This table is the starting point for a curated `__init__.py` or
capability-specific boundary. A package may add private helpers, but callers
outside the package should enter through these supported operations.

## Context

The work in
[`split-command-logic.md`](../split-command-logic.md) established reusable
application operations and converted the Typer CLI into an adapter over them.
That goal is complete. This plan owns the work that follows from it: making
the resulting architecture deliberate, discoverable and maintainable rather
than relying on readers to infer boundaries from file names.

The immediate motivation is maintainability after time away from the code.
Other code in the project may need to call capabilities through a limited
contract, but that contract is not necessarily a supported external public API.
Here, "public" means a discoverable project-internal surface with explicit
semantics and stable ownership.

## Goal

Organize Argus around explicit data lifecycles and a small number of clearly
named capabilities whose contracts can be understood without reading every
implementation module.
Preserve supported CLI behavior and extracted application operations, except
for approved breaking cutovers, while
removing avoidable ambiguity about:

- which component owns each authoritative or derived dataset;
- how data is persisted, identified, versioned, invalidated and retired;
- how callers obtain a coherent view without depending on storage tables;
- where a caller enters a capability;
- which types form that capability's contract;
- which modules are implementation details;
- who owns resources and cache invalidation;
- where validation, calculation, persistence and presentation belong;
- which collaboration boundaries justify Protocols or facades.

The architecture should favor local readability over framework-like
abstraction. It should be possible to answer "where do I start?" in a few
steps, then follow one clear path into the implementation.

## Non-goals

- Re-extract already completed Typer orchestration.
- Implement a local web server or select an HTTP framework.
- Split market history or orders into separate applications.
- Convert the whole project to Protocols, `msgspec.Struct`, or another model
  style.
- Add cache state before its source identity and invalidation model are
  understood.
- Preserve pre-refactor internal APIs through compatibility shims. Migrate
  maintained callers directly or record their deferred migration.

## Current starting point

- Fetch and report application operations exist under
  `src/pfmsoft/eve_argus/application`.
- CLI commands own option parsing, progress, warnings, rendering, output files
  and exit status.
- Application modules do not import Typer or Rich.
- `application/__init__.py` currently exposes no curated entry surface.
- Callers import operations and models from individual application modules.
- `EveArgusResources` owns entered resources for legacy fetch operations.
  The new history fetch instead owns its native snapshot, `HistoryStore`, and
  Eve Link client independently.
- Report collectors generally open their own scoped static and data-store
  resources and return typed reports.
- `ArgusSnapshot` is the native release-pinned static-data boundary.
  `StaticSnapshot` and its cache-backed market-group reads have been removed.
- Native market paths are derived during import and queried from the static
  release. Do not add a separate cache for them.
- Market-history and market-order summary-generation snippets are maintained
  in the snippets package for use during refactoring. The new history store
  already uses the history snippet for its transactional rolling summary;
  separate summary caching is not implemented.
- `market_orders_database` is configured, but current market-order records are
  stored with other dynamic ESI data in `argus_dynamic_database`. The
  architecture plan must resolve whether that split remains accidental or
  becomes an explicit ownership boundary.
- The future server remains outside this plan's implementation scope.

## System model

The architecture has two primary flows: one acquires and publishes
authoritative data; the other consumes coherent data to produce results.
“Layer” describes responsibility, not a requirement for one Python package or
class per box.

```text
Acquisition and publication:
  eve-link / ESI       manifest-linked SDE source
          \                    /
    source validation and release lifecycle
                     |
             authoritative stores
      Argus ESI snapshots   static snapshot/mirror
                     |
       revisions, retention and derived publication

Consumption:
  authoritative stores + static snapshot + local inputs
                     |
       typed repositories/readers and scoped snapshots
                     |
         pure calculations and derived-data lookup
                     |
       application operations and report collectors
                     |
               structured typed results
                     |
                  output adapters
             CLI, files, JSON, future HTTP
```

Source acquisition ends at validated authoritative publication. Consumption
begins from typed reads and does not use acquisition clients directly.
Adapters choose presentation; lower layers do not call upward into a CLI,
renderer, report file or HTTP adapter.

## Data ownership and lifecycle

### 1. External source data

Argus has two major external source paths:

#### Static reference data through the native SDE source

- The native static package obtains supported SDE schemas and datasets
  directly from one release manifest; it does not read or require an Eve-SD
  database for these imports.
- Argus imports supported records into its own release databases and owns
  publication, pinned reads, derived market paths and rollback.
- The downloaded official SDE data remains the upstream source. Maintained
  static consumers use native records; Eve-SD snapshot adapters are removed.

#### Dynamic ESI data through `eve-link`

- `eve-link` owns request execution, HTTP caching, pagination, authentication,
  rate-limit coordination and ESI result models.
- Argus owns validation into its own domain/storage models and persistence of
  the ESI snapshots needed after the request completes.
- An in-memory ESI result is not durable Argus data until a validated write
  succeeds.
- Direct `eve-link` HTTP-cache entries are not substitutes for Argus's
  authoritative ESI history.

#### Local and caller-supplied inputs

Not all inputs come from ESI or static data. Application operations can also
consume:

- validated Argus and companion settings;
- configured market hubs, account defaults and credential names;
- selection files and explicit caller selections;
- report options and calculation parameters;
- a caller-supplied clock or generation time;
- temporary user-specific goals or planning inputs.

These inputs need typed validation and, where results are cached, must
participate in the cache/result identity. They do not become authoritative
application data unless Argus explicitly persists them with an owner and
lifecycle.

### 2. Authoritative storage

Authoritative data is the stored evidence from which correct consumers can be
rebuilt. There are two authoritative Argus owners:

- **Argus static store:** supported SDE records imported into immutable
  Eve-Argus release databases. The official SDE release remains the upstream
  source, not the read store for native Argus consumers.
- **Argus ESI stores:** validated, source-identified ESI records persisted in
  Argus-owned SQLite databases.

An Argus ESI store must define:

- the source endpoint or logical dataset;
- scope identity, such as region, type, corporation or universe;
- request/response identity;
- received and source expiry times;
- validation/schema version;
- freshness and retention policy;
- write and replacement behavior;
- revision identity for readers and derived invalidation;
- deletion or recreation semantics.

The physical database grouping must follow lifecycle, transaction and query
needs. A single database is not automatically required, and a separate file is
not automatically justified. Decide whether market orders, market history and
other dynamic snapshots need:

- independent retention and replacement;
- independent initialization and availability;
- separate write contention boundaries;
- coordinated cross-dataset reads;
- a common metadata and revision model.

The currently configured but unused `market_orders_database` must either become
a deliberate owner boundary or be removed.

### 3. Derived data

Derived data falls into four categories:

1. **Transient calculation results**
   - scoped to one operation;
   - returned to a caller or kept briefly in memory;
   - no durability or invalidation mechanism required beyond the operation.

2. **Reusable calculation cache**
   - deterministic from authoritative inputs;
   - disposable and safe to rebuild;
   - stored in a named `diskcache-oxide` cache;
   - keyed by complete source revisions, options and calculation versions.

3. **Persisted materialized dataset**
   - retained because rebuilding is expensive or its historical value is part
     of the application;
   - explicitly owned by an Argus capability, never treated as disposable cache;
   - has schema, provenance, lifecycle, validation and recovery rules.

4. **User-requested artifact**
   - a report, export or file generated for presentation or external use;
   - not an input cache and not authoritative application state;
   - may be regenerated from typed result data.

A derived value must not be classified as both cache and authoritative state.
Relationships derived entirely from static data belong to the static-data
package and must be included in the release import and publication lifecycle.
Market paths are an example. Published type IDs are a convenience query over
the stored `types.published` field, not persisted derived state.

For native market paths, query the persisted release data directly; do not add
a separate derived-data cache. The legacy cache and its ownership have been
removed.

### 4. Consumers

Consumers transform or query owned data. Keep these categories distinct:

- **selectors and validators:** resolve requested regions, types, scopes and
  modes against a coherent static/data view;
- **calculations:** pure or side-effect-free transformations of typed inputs;
- **queries/read models:** shape authoritative records into a coherent typed
  view without changing storage policy;
- **report collectors:** coordinate stores, calculations, freshness checks and
  provenance into structured report results;
- **application operations:** orchestrate fetch, persistence, lifecycle and
  consumer workflows for Python callers.

Report collectors and calculations should return typed results. They should not
choose terminal formatting, filenames, exit statuses, or JSON/CSV policy
unless that output is itself the report's defined data contract.

### 5. Presentation and output adapters

Adapters are responsible for how a typed operation is requested or shown:

- Typer commands;
- terminal progress, warnings and exit status;
- JSON, CSV, Markdown, or HTML rendering;
- path validation and file writing;
- a future HTTP adapter.

These adapters may select between application operations and translate errors,
but must not implement storage reads, source updates or domain calculations.
File output remains an adapter concern; reusable report preparation does not.

## Eve-Argus static database

The native static package imports supported SDE datasets into Eve-Argus
release databases and exposes typed, release-pinned snapshots. Maintained caller
migration and legacy static-path removal are complete.

The implementation plan and current migration status are recorded in
[`eve-argus-static-data.md`](eve-argus-static-data.md).

The static import trusts official EVE Online records and does not perform full
per-record JSON Schema validation. It converts source records directly to
Eve-Argus models, retains official dataset schemas and compares them with the
application-supported baseline before publication. Schema differences require
review and stop import; conversion and database failures remain explicit.

Eve Argus must expose its supported SDE release ID and build number through
the CLI. Update this application metadata with the supported schema baseline
when model support changes. Use build-number schema changelog entries to help
identify changes, without replacing the schema comparison gate.

An independent schema preflight is implemented and can run without importing
or publishing data. It compares supported schemas against the packaged
baseline. The static-data plan records the native Python source contract and remote CLI
preflight. The CLI requires `--download` and checks all supported schemas;
custom native Python sources may provide changelog-based preflight.

The native import obtains SDE assets through direct manifest-linked downloads.
Eve Argus owns the imported data and its contracts; the legacy Eve-SD database
path is not the native source or read boundary.

The static database must contain:

- supported SDE source records after conversion;
- Eve-Argus typed static models;
- localized source values;
- complete market paths;
- type records with their source publication flags;
- source release identity;
- schema and derivation versions;
- source provenance and validation results.

Database queries must return Eve-Argus models.
Consumers must not need Eve-SD record classes or Eve-SD database internals.

The application language defaults to English (`"en"`). Static queries use the
configured language unless the caller overrides it. During import, prepare
values for each supported language using the requested translation, then
English, then `"Undefined"`. Log fallbacks during import and return the
prepared strings at query time.

The Eve-Argus static database is authoritative for ordinary Argus reads.
Official SDE releases remain the upstream source. Argus downloads supported
assets directly and owns local generation rollback and re-import. Normal reads
must not fall through to Eve-SD database internals.

### Static import lifecycle

The implemented import lifecycle is:

1. Argus reads one SDE release manifest and downloads supported schemas and
   datasets into a temporary source.
2. Argus checks supported schemas against its baseline and converts the
   selected records into a new staged generation.
3. Argus derives affected indexes and materialized datasets in the same staged
   publication boundary.
4. Argus verifies source revision, tenant, supported model versions and
   derivation versions.
5. Argus atomically activates the new release.
6. Readers use only the active Eve-Argus static snapshot until a later
   publication.
7. Rollback activates a retained, verified Eve-Argus static database.
   It must not perform an unchecked fallback read from Eve-SD.

The import must preserve enough source identity to detect stale data,
mismatched releases and same-release replacement content.

## Access APIs

Define a separate, narrow access surface for each owned data family.

### Static-data access

- lifecycle API: initialize, import, list generations and reports, inspect
  active state, activate a retained generation, validate, recover, and prune
  under explicit offline maintenance;
- import API: stage a selected manifest-linked SDE release, convert supported
  records and validate the derived data;
- source API: remain available only to the static-data package for
  manifest-linked SDE downloads and staging;
- snapshot API: pin one Eve-Argus static release and return Eve-Argus models;
- localization API: accept an optional language override and return values
  prepared during import;
- derived lookup API: release-consistent derived relationships;
- schema compatibility API: compare Argus-supported expectations with a
  candidate release before import/publication;
- capability: a snapshot lifetime clearly prevents mixing releases.

Other capabilities must not query Eve-SD source objects or database tables.

### ESI store access

For each persisted ESI dataset:

- `write`/ingest operation accepts only validated source records plus provenance;
- `current` or `latest` read resolves the active usable snapshot;
- scoped reads return typed records and source metadata;
- revision read supplies the authoritative identity used by derived caches;
- mutation and revision advancement occur in one transaction.

Consumers should not open tables or know SQL layouts through the application
boundary. A future server or CLI uses the same typed operations.

### Derived-data access

- calculation API: accepts typed authoritative inputs and options;
- cache-aware lookup API: returns the same result on hit or validated rebuild;
- persisted-materialized API: uses a durable repository and explicit lifecycle;
- result metadata identifies source revisions, options and algorithm version.

A cache backend is an implementation detail. Callers should request a
summary or derived dataset, not a cache key.

## Storage inventory to settle

Classify every current dataset before moving it or changing its schema.

| Data family                                           | Current/proposed owner | Durability class                                     | Minimum access API                                   | Main consumers                                          |
| ----------------------------------------------------- | ---------------------- | ---------------------------------------------------- | ---------------------------------------------------- | ------------------------------------------------------- |
| Static releases, schemas and records                  | static area            | Argus-owned authoritative release databases                 | lifecycle plus pinned typed reads                  | fetch selection, reports, exports, validation           |
| Derived market-group graph                            | static area            | persisted static-derived data with per-release identity | `derived_records(snapshot/source)`                  | selection, reports, exports                             |
| Market history responses/records                      | market-history area    | authoritative ESI snapshot store in its own database | ingest, scoped read, latest, revision                | history summaries, station trades, scrapmetal, industry |
| Market orders                                         | market-order area      | authoritative ESI snapshot store in its own database | ingest, latest response, scoped records, revision    | price summaries, hub/station trades, industry, PI       |
| Universe prices                                       | Argus                  | authoritative ESI snapshot store                     | update, latest, scoped read                          | pricing inputs and reports                              |
| Industry system indices                               | Argus                  | authoritative ESI snapshot store                     | update, latest, system read                          | industry calculations                                   |
| Corporation blueprints/jobs                           | Argus                  | authoritative ESI snapshot store                     | update, latest by corporation, scoped read           | corporation reports and name enrichment                 |
| Character attributes/skills/inventory/blueprints/jobs | character area         | authoritative ESI snapshot store in its own database | update, latest by character, scoped read, revision   | character reports, calculations and planning            |
| Corporation members/inventory                         | corporation area       | authoritative ESI snapshot store in its own database | update, latest by corporation, scoped read, revision | corporation reports and authorization-aware views       |
| Order summaries                                       | Argus                  | disposable calculated cache initially                | summary(request) with source revision                | reports, industry, calculations                         |
| History summaries                                     | market-history area    | rolling materialized summary in the new history store; other windows on demand | summary(region/type/window) with source revision | reports, industry, scrapmetal |
| Report/collection result                              | application operation  | operation-local typed result                         | collect(request)                                     | CLI, file renderers, future HTTP                        |
| Rendered report or export                             | adapter output         | user-requested artifact                              | render(result) and write(path)                       | terminal and external consumers                         |

The table mixes implemented owners and proposed boundaries; it is not a mandate
for one repository class per row. Static storage and the new history store are
implemented. Market orders and other dynamic snapshots still share
`argus_dynamic_database`; separate market-order, character, and corporation
stores remain proposed. Legacy history readers still use the old history store.

## API shape by responsibility

Prefer names that tell the caller what is owned and returned:

| Responsibility       | API shape                                                                 | Does not expose                                 |
| -------------------- | ------------------------------------------------------------------------- | ----------------------------------------------- |
| Source acquisition   | async fetch operation returning typed source results or outcomes          | persistence, HTTP internals or Typer            |
| Authoritative ingest | typed `store_*` operation plus validation and provenance                  | raw SQL or cache keys                           |
| Authoritative read   | `latest_*`, `records_*`, `summary_source_*`, or a scoped reader           | table layout                                    |
| Static snapshot      | context-lifetime object with pinned `release_id` and typed record methods | mutable active-release assumptions              |
| Calculation          | pure `calculate_*` accepting typed records and options                    | settings paths, ESI clients, cache handles      |
| Derived lookup       | `get_*` or `load_*` with validated rebuild on miss                        | backend serialization                           |
| Report collection    | `collect_*` returning typed reports and optional typed events             | rendering and file policy                       |
| Presentation         | `render_*`, output preflight and write operation                          | source acquisition or authoritative persistence |

For reads that may become inconsistent across multiple statements, expose a
scope object or transaction/snapshot rather than returning independent raw
connections. A narrow reader Protocol is preferable to passing a connection
through unrelated capability APIs.

## Candidate code responsibility map

Keep existing package names while the architecture is settled, but assign
clear roles:

- `esi_source`: typed source acquisition and conversion through `eve-link`,
  with no durable store;
- legacy `esi` and `fetch_esi`: remaining acquisition and persistence workflows
  awaiting separately planned migration; not the target source boundary;
- `static`: manifest-linked SDE import, Eve-Argus static database, schema
  compatibility, typed static queries, precomputed static relationships and
  static-derived coordination;
- `market_history_new`: implemented independent history persistence, typed
  reads, updates, revisions, and rolling summaries;
- legacy `market_history`: retained storage and readers awaiting consumer
  migration; remove and rename temporary interfaces only after that cutover;
- `market_orders` (or the existing `dynamic` order subset): authoritative order
  snapshots, typed reads, revisions and summaries;
- `characters`: character-scoped durable datasets and queries;
- `corporations`: corporation-scoped durable datasets and queries;
- `universe`/`dynamic`: prices, industry indices and other small global ESI
  snapshots until they justify separate capabilities;
- `calculations` and focused domain modules: side-effect-free transformations;
- `application`: use-case orchestration and curated capability entry surfaces;
- `reports`: structured report models/calculation contracts;
- `reports/*_render.py` and `cli`: presentation and file/terminal adapters;
- cache-specific modules: serialization, backend policies, source identity and
  rebuilding behind the owning capability.

Do not move all logic into `application` and make it an oversized “misc”
package. Application orchestration should call domain calculations and owned
stores, not contain their complete algorithms.

The capability package is the default home for its models, repository/query
code, schema, calculations, progress-independent operations and tests. An
implementation may call a lower-level shared infrastructure package, but
another capability should call its public surface rather than its private
repository module.

## Data identity and provenance contract

Every persisted authoritative or derived record must have an answer to:

- Which source produced it?
- Which tenant, endpoint, dataset and scope identify it?
- Which response or release does it belong to?
- When was it received, generated or published?
- What freshness/expiry policy applies?
- Which schema, converter, model and algorithm version shaped it?
- Which revision must change when underlying content changes?
- Is it authoritative, materialized, cached or merely an output artifact?

Define a small shared provenance vocabulary where useful, but do not force
unrelated datasets into one oversized record. Provenance is an invariant, not
a substitute for dataset-specific typed models.

## Missing cross-cutting concerns

The plan must also settle these areas because they cross storage and consumers:

1. **Freshness and staleness**
   - distinguish source expiry, Argus policy, missing data and warnings;
   - never hide stale-source decisions inside a cache.

2. **Consistency and concurrency**
   - define read snapshots, write transactions, locks and long-running readers;
   - coordinate static release changes with dependent derived state;
   - define concurrent ESI replacement and report behavior.

3. **Schema and migration policy**
   - version SQLite schemas and persisted typed records;
   - define recovery for incompatible generated SDE models and Argus records;
   - distinguish fresh-start stores from retained user data.

4. **Retention and cleanup**
   - set retention for history, ESI responses, materialized datasets and caches;
   - distinguish cache eviction from authoritative deletion;
   - define retention on failure and partial publication.

5. **Authentication and authorization scope**
   - keep credentials and tokens owned by `eve-link`/auth-manager;
   - persist only the character/corporation/source identity required for
     provenance, not reusable credentials.

6. **Cancellation and progress**
   - preserve committed updates when a batch is cancelled;
   - define task cleanup, event ordering and callback failure behavior;
   - keep terminal progress outside application operations.

7. **Errors and diagnostics**
   - categorize input validation, missing source, stale/incompatible source,
     storage failure, network failure and cache failure;
   - identify expected recoverable errors versus programmer bugs;
   - include actionable recovery guidance without presenting all errors as
     successful fallback.

8. **Observability**
   - define logging at source acquisition, publication, cache misses/outages,
     derivation, and adapter output boundaries;
   - keep timings and metrics useful without logging credentials or raw
     sensitive payloads.

9. **Configuration and initialization**
   - settings resolution remains side-effect-free;
   - explicit initialization creates schema/config/cache directories;
   - configuration management must not reset source stores, credentials or
     materialized data.

10. **Testing and fixtures**
    - fake external `eve-link` and native static `ReleaseSource` boundaries;
    - controlled stores for replacement, rollback, corruption and recreation;
    - parity tests for derived caches;
    - one normal usage path per capability and focused failure tests.

## Design principles

1. **Start from capabilities, not directories.**
   Organize entry points around the work a caller wants to perform, such as
   fetching a snapshot, selecting history types, or collecting a report.

2. **Keep contracts small and intentional.**
   A capability exposes only typed requests, outcomes, events and errors needed
   by its callers. Internal helpers remain private in practice even when
   Python does not enforce privacy.

3. **Make resource ownership visible.**
   Names and contracts should show whether an operation opens its own
   resources or requires a caller-owned entered resource. Failure cleanup
   belongs to the same boundary.

4. **Use Protocols for collaboration, not decoration.**
   Use a Protocol when different implementations or test doubles are meaningful
   at a boundary, such as cache backends, progress sinks, static snapshots or
   resource providers. Do not add one merely to wrap a single concrete class.

5. **Separate categories of work.**
   Selection and validation, calculation, storage, application orchestration,
   and terminal/file presentation must remain distinguishable. Sharing a
   module does not imply sharing a responsibility.

6. **Prefer direct, named flows.**
   Use short typed operations and explicit control flow. Avoid clever dispatch,
   opaque registries, broad option dictionaries and abstractions whose only
   purpose is to reduce line count.

7. **Keep cache policy behind its owner.**
   Domain and report code should consume a calculation or collection operation,
   not reach into `diskcache-oxide`, cache keys or serialization details.
   Authoritative invalidation state must not live only in an evictable cache.

8. **Optimize for re-entry.**
   A reader should find the entry point, contract, resource owner and common
   failure behavior before entering implementation details. Include one
   representative caller path for each completed boundary.

9. **Make data durability a contract.**
   A caller must be able to tell whether data is authoritative, materialized,
   disposable cache, or operation-local. Storage location alone is not the
   classification.

10. **Never derive identity from path or timestamp alone.**
    A database path, response time or release ID is useful scope but does not
    prove content identity. Revisions and source content identities must
    account for replacement, recreation, rollback and backfill.

## Architecture questions to resolve

The system model above supplies the architecture vocabulary. Resolve the
remaining questions before reorganizing additional capabilities; do not reopen
completed child-plan decisions without a new requirement.

### 1. Capability boundaries

For each major area, decide whether it is one capability or several:

- static-data source, schema compatibility, Eve-Argus static database,
  snapshot reads and derived publication, including known market paths and
  published type IDs;
- ESI source acquisition and response conversion;
- market-history storage, querying and summaries;
- market-order storage, querying and summaries;
- character-scoped data;
- corporation-scoped data;
- universe/global ESI snapshots;
- snapshot update workflows for global, character and corporation datasets;
- calculations and report collection;
- export collection versus export presentation;
- cache ownership and invalidation.

Record the chosen boundary in a short capability map. Do not reorganize code
only to make the map visually uniform.

### 2. Curated entry surfaces

Decide which operations and types should be imported from `application` or a
small capability-specific boundary module. Internal callers should not bypass
that surface merely because a private implementation is importable.

Avoid turning `application/__init__.py` into an unmaintainable catalog. If a
surface becomes large, group related operations into explicit capability
modules rather than exposing implementation files individually.

### 3. Resource and error contracts

For each entry point, document:

- caller-owned versus operation-owned resources;
- synchronous or asynchronous execution;
- success result shape;
- expected validation and operational exceptions;
- progress/event behavior and callback failure semantics;
- transaction and cleanup guarantees.

Prefer a small number of explicit request/result types over many positional
arguments, but do not create request objects for trivial operations.

### 4. Storage and calculation boundaries

Clarify where source reads, derived calculations and persistence meet.
In particular:

- report collectors may read authoritative data and return typed reports;
- calculators should not need settings or terminal concerns;
- cache code should remain behind a small owner-specific contract;
- application operations may coordinate these parts but should not absorb
  their detailed algorithms.

### 5. Physical Argus storage

The proposed physical-owner decisions are:

- static-data releases use separate release databases;
- market history uses a separate database;
- market orders use a separate database;
- character data uses a separate database;
- corporation data uses a separate database;
- universe and small global snapshots retain their current owner unless a
  measured need requires a separate store.

The decision must account for initialization, migration, transaction scope,
cross-dataset reads, query performance, lock contention, backup behavior and
the number of resource handles callers need.

Static release databases and independent history storage are implemented.
Market orders, character data, and corporation data still use shared dynamic
storage; their independent databases are not implemented merely because this
plan proposes them.

For each chosen database, define:

- schema version;
- owned tables and revision tables;
- read-only and read-write connection rules;
- initialization and migration authority;
- transaction and foreign-key boundaries;
- retention and replacement behavior.

### 6. Summary caches

Any separate cache work needs an authoritative revision before implementation.
The new history store's rolling summary is already materialized with its source
rows; it is not a disposable cache or unfinished cache work.

Cache identity must include:

- market orders: a database identity plus an immutable response/source
  identity, including replacement, deletion and recreation;
- market history: a database identity plus a transactionally maintained
  region/type revision covering replacements and backfills;
- exact normalized date windows and all result-affecting options;
- serialization, algorithm and model versions in the cache key.

Cache calculated summaries only. Recalculate on a miss or outage; never use a
stale entry to mask changed or missing authoritative data. Preserve each
caller's existing window, provenance and missing-data semantics.

The market history summary and order summary implementations now exist in the
`src/pfmsoft/eve_argus/snippets` package as externally maintained code snippets.
When the market history and order summary generation is refactored, use these
code snippets as the implementation source rather than recreating or
independently maintaining equivalent summary algorithms.

### 7. Re-entry documentation

For each capability, add only enough maintained documentation to provide:

- purpose and ownership;
- entry point and representative usage;
- resource lifecycle;
- expected errors;
- private implementation locations.

Tests may serve as representative usage, but a reader should not need to
search dozens of tests to find the normal path.

## Proposed phases

### Phase 1: data, capability and dependency map

- Inventory every authoritative and derived dataset, its current owner,
  physical store, lifetime, retention and consumers.
- Classify each as source-owned authoritative, Argus authoritative,
  materialized, disposable cache, operation-local, or output artifact.
- Inventory the application entry operations, their models, resources and
  callers.
- Use the implemented `static` and `esi_source` packages as source-boundary
  baselines. Confirm the remaining boundaries for market history, market
  orders, characters, corporations, universe snapshots, calculations/derived
  data, application workflows, reports and adapters.
- Map dependencies among CLI, application, storage, calculations, static data,
  caches and rendering.
- Compare representative history and order summary calculations in SQL and
  Python; identify which semantics and provenance fields each path preserves.
- Identify bypasses, duplicated orchestration and accidental low-level
  imports.
- Record a proposed boundary for each capability without changing behavior.

**Exit criterion:** the data ownership inventory and capability map are
reviewable and identify which questions require decisions versus
straightforward cleanup.

### Phase 2: settle storage and access contracts

- The ten-dataset manifest-linked import and native caller cutover are complete.
  Plan any additional dataset support as a new slice; do not restore Eve-SD
  source paths.
- Verify typed Eve-Argus query results and requested-language localization.
- Define and test static-derived import data, including market paths, and the
  published-type convenience query over `types`.
- Confirm the separate physical databases for static releases, market history,
  market orders, character data and corporation data.
- Define source identity, response identity and transactional revisions for
  each authoritative ESI dataset.
- The ESI source package uses msgspec for response models and validation.
  Evaluate model choices for other categories independently.
- Maintain static-release schema checks. Keep ESI support pinned to one
  compatibility date; changing it requires an Eve-Argus code/model update,
  not runtime multi-schema reporting.
- Define durable materialized datasets separately from disposable caches.
- Decide the curated entry surfaces and their public/internal status.
- Define the Protocols that are justified by real collaboration.
- Clarify resource ownership and error contracts.
- The isolated market-history contracts and fetch CLI integration are complete.
  Plan remaining reader migrations against their recorded revision and
  rolling-summary decisions.
- Update this plan with settled decisions and rationale.

**Exit criterion:** implementation can proceed without inventing storage,
identity or access semantics at each call site.

### Phase 3: implement the first storage/access slice

The independent history store and fetch CLI cutover implement the first slice.
Complete its remaining reader/report migration before treating this phase as a
fully migrated storage-to-consumer pattern.

- Build one narrow authoritative store access boundary with its revision
  contract, such as market orders or market history.
- Place cache behavior, if applicable, behind that owner boundary.
- Build one curated application/report surface over it.
- Update direct callers and focused tests.
- Add representative usage and module-level documentation.
- Review the result for discoverability before expanding it.

**Exit criterion:** one data family proves the storage-to-consumer pattern
without broad churn.

### Phase 4: extend deliberately

- Apply the proven pattern to the remaining authoritative and derived data
  families.
- Keep separate summary-cache work conditional on correctness, parity, and
  useful measured improvement.
- Preserve the implemented market-history rolling summary as a materialized
  result per the package plan, not as a separate cache.
- Evaluate any market-order summary cache independently.

### Phase 5: cleanup and validation

- Remove superseded imports only when no concrete caller depends on them.
- Ensure CLI modules remain adapters without moving presentation into the
  application layer.
- Run focused and full tests, lint, formatting and type checks.
- Update maintained documentation for durable architecture decisions.

## Evaluation checklist

For each proposed boundary, ask:

- Is the data authoritative, materialized, disposable cache, operation-local,
  or an output artifact?
- Which component is responsible for retaining and recovering it?
- Which source identity and revision must change when content changes?
- Can a new or returning reader identify the supported entry point quickly?
- Does the contract hide a real implementation detail rather than merely move
  code?
- Is resource ownership explicit?
- Are source/provenance guarantees visible and enforceable?
- Can the implementation be tested without a CLI or external service?
- Does the abstraction improve substitution, lifecycle ownership, or
  caller clarity?
- Would deleting the abstraction make the code simpler without losing a
  requirement?

If a proposed layer fails these questions, keep the concrete code.

## Completion criteria

- The original CLI-to-application extraction remains complete.
- Every current dataset has an explicit owner, durability class, lifecycle and
  typed access surface.
- Supported SDE datasets are stored in immutable Eve-Argus static release
  databases.
- Queries return Eve-Argus models and support requested-language localization.
- Known static-derived relationships are included in the static import and
  release publication lifecycle. Market paths and published type IDs are
  available through the static-data snapshot API.
- Argus ESI snapshots have durable provenance and revisions that change
  transactionally with source data.
- ESI consumers use the standalone source package through a reviewed
  integration plan.
- Each major capability has a documented, discoverable entry surface.
- Internal callers use those surfaces instead of importing private
  implementation helpers.
- Resource ownership, expected failures and progress semantics are explicit.
- Protocols exist only at justified collaboration boundaries.
- Static and cache invariants survive miss, outage, corruption, replacement,
  rollback and stale-source conditions.
- The market-history rolling summary follows the isolated package plan.
  Any separate summary caches have verified revisions and parity tests or
  are explicitly rejected with a recorded reason.
- Physical ESI database boundaries are deliberate and the unused
  `market_orders_database` setting is resolved.
- Derived cache, materialized dataset, and report artifact lifecycles are not
  conflated.
- A returning reader can find one representative usage path for every
  application capability without reading CLI internals.
- Full tests, targeted lint, formatting and type checks pass.
