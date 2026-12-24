# Application architecture and code boundaries

## Status: active

## User edits, integrate this with plan

To support the goal of dividing the code up into manageable chunks, Lets describe the areas of responsiblity. These areas should have their own package, with a "public" access surface. The areas should, to the degree that is reasonable, contain all the code related to their responsiblities. Note names are all working names. Some of the best logical names may already exist int he old code base. In that case when refactors are done we can change the refactor names to be the prefered names.

- Static Data - Contains code related to Eve static data. Hides all eve-sd surface.
  - Define Argus versions of the static data models using frozen dataclasses (contrast and compare using msgspec strut instead). Note that one improvement of the argus models can be to restrict LocalizedString to a single definable language. The full Localized string is imported to Argus database, and queries allow localization.
  - Keep a copy of the eve-sd schemas used to define the datamodels, for use in detecting schema changes compared to another set of schemas. Used to detect possible conficts before import of static data.
  - provide a facade to allow control of eve-sd behavior, like sync.
  - allow import of eve-sd data to the argus static database
  - Has a database of a subset of the static data from eve-sd. Records stored support retrieving the Argus static models.
  - Some Names
    - FetchRaw - Load the unaltered records from eve-sd database
    - ValidateSchema - compare the recorded schema against another set of schemas, eg. before loading a new static dataset release. NOTE consider moving this functionality to eve-sd if it show promise.
    - Import - import the subset of static data used by eve-argus
    - Query - Laod records for the eve-argus static database, into argus static models. Primary public facing command set.

- EVE ESI - Fetch data from the EVE ESI
  - Provides functions to build requests and fetch data using eve-link.
  - Define Argus datamodels of the esi response data, as dataclasses or msgspec.strut.
  - can compare esi schema versions, and report schema mismatches between the schema used to create the argus esi data models and another schema. eg. see if a new schema response is compatable with existing models.
  - Provides functions to fetch data and return argus esi datamodels.
  - Does not offer a database to store argus esi datamodels.
  - Some Names
    - FetchRaw - Fetch the raw data from esi via eve-link
    - ValidateSchema - report response schema differences between two esi schemas. NOTE Consider moving this functionality to eve-link if it shows promise.
    - Fetch - fetch argus esi datamodels - calls fetchraw internally.

- Market History - Functionality related to storing, summarizing and querying market history
  - Market history sees one row per region per day of new data, Low volitility.
  - Has sqlite db to store market history records. This is likely a separate db, to avoid migration issues when an unrelated part of the schemas changes.
  - db offers query interface
  - Might have cache to store calculated market history summaries
    - Question, can a market history summary be calculated with an sql query? If so, does that provide benefits over loading a set and caclulating all at once in python? What code flows would we use to support the possibilty of a cached value?

- Market Orders - Functinality related to storing, summaraizing, and querying market orders.
  - Market orders have high volatility, orders could be updated every five(?) minutes, per region. The actual changes depend on player actions, and the five minutes is the cache max-age limit. Older orders may have little use, but do not agressively erase old data. Perhaps a database mx function can take care of stale data.
  - Has a db to store market order records
  - calculate and cache market order summary info
  - can order summaries be calculated by sql query, and is there an advantage to mass calculations in python instead?

- Characters - Stores data directly related to EVE characters.
  - has a sqlite database
  - some datasets to store
    - Attributes
    - Skills
    - Inventory
    - Blueprints
    - Jobs

- Corporation - Stores data directly related to EVE Corporations.
  - has a sqlite database
  - some datasets to store
    - Members
    - Inventory
    - Blueprints
    - Jobs

## Context

The work in
[`split-command-logic.md`](split-command-logic.md) established reusable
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
Preserve the existing CLI behavior and extracted application operations while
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
- Preserve compatibility shims for pre-refactor internal module imports unless
  a concrete caller needs them.

## Current starting point

- Fetch and report application operations exist under
  `src/pfmsoft/eve_argus/application`.
- CLI commands own option parsing, progress, warnings, rendering, output files
  and exit status.
- Application modules do not import Typer or Rich.
- `application/__init__.py` currently exposes no curated entry surface.
- Callers import operations and models from individual application modules.
- `EveArgusResources` is the entered async resource owner for fetch operations.
- Report collectors generally open their own scoped static and data-store
  resources and return typed reports.
- `StaticSnapshot` is a release-pinned static-data boundary.
- Derived market-group caching uses one Argus-owned cache root with a named
  `diskcache-oxide` child cache. A small SQL state row remains authoritative.
- Market-history and market-order summary caching are not implemented.
- `market_orders_database` is configured, but current market-order records are
  stored with other dynamic ESI data in `argus_dynamic_database`. The
  architecture plan must resolve whether that split remains accidental or
  becomes an explicit ownership boundary.
- The future server remains outside this plan's implementation scope.

## System model

The architecture has five major data and use layers. “Layer” describes
responsibility and dependency direction, not a requirement for one Python
package or class per box.

```text
external sources
    eve-link / ESI        eve-sd / static data
             \                 /
          acquisition and lifecycle
                     |
             authoritative stores
        Argus ESI snapshots   embedded eve-sd
                     |
                 local inputs
          settings, selections, hubs, time
                     |
             derived calculations
        persistent datasets   disposable caches   in-memory results
                     |
              application use cases
        fetch, select, validate, collect, update, plan
                     |
                  consumers
             reports and calculations
                     |
                    adapters
             CLI, files, JSON, future HTTP
```

Dependencies should flow downward through a use case, with adapters choosing
presentation. Presentation code may coordinate output from application
results, but lower layers must not call upward into a CLI, renderer, report
file, or HTTP adapter.

## Data ownership and lifecycle

### 1. External source data

Argus has two major external source paths:

#### Static reference data through `eve-sd`

- `eve-sd` owns acquisition, tenant binding, release storage, rollback and
  retained-release integrity for static EVE data.
- Argus consumes release-pinned reads through an explicit static snapshot
  boundary.
- Argus owns static release lifecycle coordination where Argus-specific
  derived state must remain consistent.
- Argus must not copy the full static dataset merely to offer a more convenient
  query API. A copy requires demonstrated query, transaction or ownership
  requirements.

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
rebuilt. There are two authoritative owners:

- **`eve-sd` authoritative store:** its retained release snapshots and related
  static content.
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
   - explicitly owned by Argus or `eve-sd`, never treated as disposable cache;
   - has schema, provenance, lifecycle, validation and recovery rules.

4. **User-requested artifact**
   - a report, export or file generated for presentation or external use;
   - not an input cache and not authoritative application state;
   - may be regenerated from typed result data.

A derived value must not be classified as both cache and authoritative state.
Derived market groups, for example, use a disposable cache for the bulky value
and an authoritative SQL identity row for its lifecycle pointer.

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

## Static data ownership option: Argus-controlled mirror

The proposed default remains to read static data from the embedded `eve-sd`
database. However, Argus may maintain a purpose-built mirror of selected SDE
datasets when the benefits justify the extra ownership and schema work.

In this option:

- `eve-sd` remains the release downloader, source validator and provider of
  retained upstream snapshots;
- Argus selects the datasets it supports and imports them into an Argus-owned
  database;
- reports, fetch selection and Argus derivations read the Argus mirror, not the
  embedded `eve-sd` database, during normal operation;
- Argus owns the active-mirror pointer, schema, generated/typed load models,
  indexes, derived tables, revisions and cross-dataset transaction;
- `eve-sd` remains available for source inspection, rollback and re-import, but
  is not a continual dependency for ordinary Argus reads.

This is a mirror of selected authoritative source data, not a disposable
cache. It requires the same explicit durability, provenance, recovery and
migration treatment as other Argus-owned data.

### Potential benefits

- One coherent Argus-controlled SQLite transaction can publish static records
  and their derived datasets together.
- Argus can define indexes, projections and query shapes around its actual
  reports and calculations rather than exposing `eve-sd`'s storage layout.
- Readers can use a stable Argus schema even when `eve-sd` changes its internal
  storage implementation.
- Static and Argus-derived data can share a single revision/publish boundary.
- Argus can choose a smaller retained dataset and avoid repeatedly converting
  the full source dataset for common operations.
- Lifecycle coordination with derived market groups and future static-derived
  data becomes simpler.
- A future server can open one coherent Argus data view without depending on
  companion application database internals.

### Costs and risks

- Argus must copy, validate and retain a second authoritative representation
  of selected static data.
- Upstream schema or supported-dataset changes can require a mirror schema
  migration and an Argus release.
- Argus must implement publication, rollback, incomplete-import recovery and
  source verification for the mirror.
- A successful `eve-sd` sync no longer implies that Argus's supported mirror is
  current; the two states must be reported separately.
- Data duplication increases disk use and introduces opportunities for drift.
- Generated record conversion occurs during import rather than at ordinary
  read time, moving failure to the lifecycle operation.
- If normal reads still fall through to `eve-sd`, consumers can silently combine
  two different lifecycle and schema models. Normal-operation fallback should
  be avoided unless explicitly designed.

### Benefits that do not by themselves justify a mirror

- A more convenient typed API: add a reader abstraction over `eve-sd` first.
- Avoiding a few converters: measure conversion cost.
- A preference for owning all databases: ownership alone is not a correctness
  or performance requirement.
- Derived caching: cache identity and transactions can be designed without
  duplicating all source records.
- Predicting future `eve-sd` changes: mirror only selected datasets with a
  demonstrated need.

### Adoption criteria

Consider the Argus mirror when one or more of these is demonstrated:

1. Required derived publication cannot be made coherent with the existing
   cross-database lifecycle and produces real recovery or correctness burdens.
2. Measured repeated typed reads or indexes are a meaningful report/fetch
   bottleneck and an Argus projection solves them without unsafe duplication.
3. Multiple Argus capabilities need a coherent transaction containing static
   records, Argus-derived rows and ESI-derived rows.
4. `eve-sd` source reads cannot provide a query shape or bounded snapshot
   needed by a real workload.
5. The mirror materially simplifies the long-lived server resource model or
   release-pinned consistency compared with coordinating two stores.

Require a prototype that measures:

- initial and incremental import time;
- disk and memory use;
- representative query latency;
- release sync, same-release replacement and rollback behavior;
- failed-import and partial-publication recovery;
- schema-change effort;
- ordinary consumer complexity versus direct `eve-sd` reads.

### Mirror lifecycle contract

If adopted, the lifecycle should be:

1. `eve-sd` downloads and retains a validated upstream release.
2. Argus selects only its supported datasets and release metadata.
3. Argus validates and imports them into a staged mirror schema.
4. Argus derives affected indexes and materialized datasets in the same staged
   publication boundary.
5. Argus verifies source revision, tenant, supported model versions and
   derivation versions.
6. Argus atomically activates the mirror release.
7. Readers use only the active Argus mirror snapshot until a later publication.
8. Rollback activates a retained verified Argus mirror, not an unchecked
   fallback read from `eve-sd`.

Mirrored source records are authoritative within Argus's supported-data view,
but `eve-sd` remains the upstream recovery source. The import must preserve a
source identity sufficient to detect stale, mismatched and same-release
replacement content.

## Access APIs

Define a separate, narrow access surface for each owned data family.

### Static-data access

- lifecycle API: create, sync, list, rollback and reset under Argus
  coordination;
- snapshot API: one pinned release with typed validated record reads;
- derived lookup API: release-consistent derived relationships;
- capability: a snapshot lifetime clearly prevents mixing releases.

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

| Data family                          | Current/proposed owner | Durability class                                     | Minimum access API                                | Main consumers                                          |
| ------------------------------------ | ---------------------- | ---------------------------------------------------- | ------------------------------------------------- | ------------------------------------------------------- |
| Static releases, schemas and records | `eve-sd`               | authoritative external snapshot                      | lifecycle plus pinned typed reads                 | fetch selection, reports, exports, validation           |
| Derived market-group graph           | Argus                  | disposable cache plus authoritative identity pointer | `market_groups(snapshot/source)`                  | selection, reports, exports                             |
| Market history responses/records     | Argus                  | authoritative ESI snapshot store                     | ingest, scoped read, latest, revision             | history summaries, station trades, scrapmetal, industry |
| Market orders                        | Argus                  | authoritative ESI snapshot store                     | ingest, latest response, scoped records, revision | price summaries, hub/station trades, industry, PI       |
| Universe prices                      | Argus                  | authoritative ESI snapshot store                     | update, latest, scoped read                       | pricing inputs and reports                              |
| Industry system indices              | Argus                  | authoritative ESI snapshot store                     | update, latest, system read                       | industry calculations                                   |
| Corporation blueprints/jobs          | Argus                  | authoritative ESI snapshot store                     | update, latest by corporation, scoped read        | corporation reports and name enrichment                 |
| Order summaries                      | Argus                  | disposable calculated cache initially                | summary(request) with source revision             | reports, industry, calculations                         |
| History summaries                    | Argus                  | disposable calculated cache initially                | summary(region/type/window) with source revision  | reports, industry, scrapmetal                           |
| Report/collection result             | application operation  | operation-local typed result                         | collect(request)                                  | CLI, file renderers, future HTTP                        |
| Rendered report or export            | adapter output         | user-requested artifact                              | render(result) and write(path)                    | terminal and external consumers                         |

The table is a classification tool, not a mandate for one repository class per
row. Some rows may share a store implementation while retaining distinct
typed access functions.

## API shape by responsibility

Prefer names that tell the caller what is owned and returned:

| Responsibility       | API shape                                                                 | Does not expose                                 |
| -------------------- | ------------------------------------------------------------------------- | ----------------------------------------------- |
| Source acquisition   | async fetch/update operation returning an ESI update outcome              | HTTP internals or Typer                         |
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

- `fetch_esi` and `eve-link` integration: source acquisition and update
  coordination;
- `dynamic`, `market_history`, and any future market-order store module:
  authoritative Argus persistence and low-level typed reads;
- `static`: pinned `eve-sd` access plus Argus-owned static coordination;
- `calculations` and focused domain modules: side-effect-free transformations;
- `application`: use-case orchestration and curated capability entry surfaces;
- `reports`: structured report models/calculation contracts;
- `reports/*_render.py` and `cli`: presentation and file/terminal adapters;
- cache-specific modules: serialization, backend policies, source identity and
  rebuilding behind the owning capability.

Do not move all logic into `application` and make it an oversized “misc”
package. Application orchestration should call domain calculations and owned
stores, not contain their complete algorithms.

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
    - fake external `eve-link` and `eve-sd` sources;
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

The system model above is the proposed vocabulary. The first review should
either accept it or revise it before code is reorganized.

### 1. Capability boundaries

For each major area, decide whether it is one capability or several:

- static-data lifecycle and release-pinned snapshots;
- market-history fetching and selection;
- market-order fetching;
- universe and corporation snapshot fetching;
- report collection;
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

The physical owner for Argus ESI stores must be decided.
First resolve whether market orders remain in the dynamic database or move to
`market_orders_database`, and whether other dynamic snapshots need independent
stores.

The decision must account for initialization, migration, transaction scope,
cross-dataset reads, query performance, lock contention, backup behavior and
the number of resource handles callers need. Do not decide from naming alone.

For each chosen database, define:

- schema version;
- owned tables and revision tables;
- read-only and read-write connection rules;
- initialization and migration authority;
- transaction and foreign-key boundaries;
- retention and replacement behavior.

### 6. Summary caches

The next cache work needs an authoritative revision before implementation:

- market orders: a database identity plus an immutable response/source
  identity, including replacement, deletion and recreation;
- market history: a database identity plus a transactionally maintained
  region/type revision covering replacements and backfills;
- exact normalized date windows and all result-affecting options;
- serialization, algorithm and model versions in the cache key.

Cache calculated summaries only. Recalculate on a miss or outage; never use a
stale entry to mask changed or missing authoritative data. Preserve each
caller's existing window, provenance and missing-data semantics.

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
- Map dependencies among CLI, application, storage, calculations, static data,
  caches and rendering.
- Identify bypasses, duplicated orchestration and accidental low-level
  imports.
- Record a proposed boundary for each capability without changing behavior.

**Exit criterion:** the data ownership inventory and capability map are
reviewable and identify which questions require decisions versus
straightforward cleanup.

### Phase 2: settle storage and access contracts

- Prototype direct `eve-sd` reads and an Argus mirror only far enough to
  compare them against the static mirror adoption criteria.
- Choose the physical ownership of market orders and other Argus ESI stores.
- Define source identity, response identity and transactional revisions for
  each authoritative ESI dataset.
- Define durable materialized datasets separately from disposable caches.
- Decide the curated entry surfaces and their public/internal status.
- Define the Protocols that are justified by real collaboration.
- Clarify resource ownership and error contracts.
- Decide how market summary source revisions will be represented and updated.
- Update this plan with settled decisions and rationale.

**Exit criterion:** implementation can proceed without inventing storage,
identity or access semantics at each call site.

### Phase 3: implement the first storage/access slice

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
- Add source-revision infrastructure only for caches with measured value.
- Prototype and validate market-order and market-history summary caches
  independently.
- Keep cache adoption conditional on correctness, parity and useful measured
  improvement.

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
- The static-source decision is explicit: either Argus reads pinned `eve-sd`
  snapshots directly, or it adopts a measured Argus mirror with a complete
  publication and rollback contract.
- Argus ESI snapshots have durable provenance and revisions that change
  transactionally with source data.
- Each major capability has a documented, discoverable entry surface.
- Internal callers use those surfaces instead of importing private
  implementation helpers.
- Resource ownership, expected failures and progress semantics are explicit.
- Protocols exist only at justified collaboration boundaries.
- Static and cache invariants survive miss, outage, corruption, replacement,
  rollback and stale-source conditions.
- Market-summary caches are either implemented with verified revisions and
  parity tests, or explicitly rejected with a recorded reason.
- Physical ESI database boundaries are deliberate and the unused
  `market_orders_database` setting is resolved.
- Derived cache, materialized dataset, and report artifact lifecycles are not
  conflated.
- A returning reader can find one representative usage path for every
  application capability without reading CLI internals.
- Full tests, targeted lint, formatting and type checks pass.
