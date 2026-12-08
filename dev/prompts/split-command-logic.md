# Refactoring CLI logic for reusable application APIs

## Goal

Prepare `eve-argus` to support a future local web server by making application
capabilities usable through Python APIs, independently of Typer commands. Keep
the current CLI as a supported interface, implemented as a thin adapter over
those same capabilities.

This work should establish stable internal boundaries first. It does not need
to implement the web server or choose its HTTP framework.

## Current starting point

- The package already separates much of its domain work into modules such as
  `fetch_esi`, `market_history`, `dynamic`, `calculations`, and `reports`.
- Some commands still own substantial orchestration and presentation. For
  example, fetch commands resolve selections, open resources, run updates, and
  report progress; report commands load inputs, collect reports, and write
  output files.
- `EveArgusResources` provides an async context-managed boundary for ESI and
  database resources. Settings currently determine the application directory,
  database paths, and companion-app settings.
- The `util` command group mounts the `eve-link`, `eve-sd`, and
  `auth-manager` CLIs directly. This is convenient in a terminal, but does not
  provide a reusable API boundary for application code.
- Market history, market orders, and other data currently live under the
  `eve-argus` application settings. A number of reports consume these stores.

Treat these as initial observations, not a requirement to reorganize every
module. Confirm actual dependencies and ownership while inventorying each
command.

## Design principles

1. **Keep the CLI at the edge.** Typer commands should parse and validate
   command-specific input, call application operations, and translate results
   into terminal output and exit statuses. Domain and application modules
   should not import Typer, Rich consoles, or CLI contexts.
2. **Expose operations, not command implementations.** Python callers should
   be able to request work using typed inputs and receive typed results or
   explicit exceptions. Keep terminal progress, formatting, and file-output
   policy in adapters unless they are deliberate application features.
3. **Make resource ownership explicit.** Define who opens, reuses, and closes
   database connections, ESI clients, static-data snapshots, and any expensive
   loaded data. Avoid module-level singleton state. Support reuse within an
   explicitly scoped application/session lifetime; do not assume memory state
   persists between CLI invocations or server requests.
4. **Separate configuration from location assumptions.** Application
   operations should receive settings/resources rather than discover files
   from the current working directory or require users to pass `eve-argus`
   private paths to companion-app commands.
5. **Preserve data integrity before compatibility shortcuts.** The planned
   removal of compatibility shims concerns old code interfaces, not silently
   abandoning or overwriting existing user databases. Decide and document any
   data migration separately.
6. **Keep boundaries proportionate.** Prefer Python APIs between packages we
   control. Use subprocess/CLI integration only where a package lacks a
   suitable API and cannot reasonably expose one.

## Proposed phases

### 1. Inventory command responsibilities

For each command group, record:

- input parsing and validation;
- domain calculations and orchestration;
- database, network, and static-data access;
- filesystem/output behavior;
- progress, warnings, and error/exit handling;
- whether the same operation is needed by another command or the planned
  server.

Use the inventory to identify concrete extraction targets. Do not move code
only to make directory names look uniform. Prioritize fetch and report flows
with reusable behavior, then cover the remaining command groups.

### 2. Define the application API and resource lifetimes

Specify a small set of typed operations and result/error contracts for the
first use cases, initially market-history and market-order fetches plus
on-demand summary generation. Keep the public surface narrow and independent
of Typer.

For each operation, decide whether it:

- accepts an existing resource/session or manages its own short-lived
  resources;
- returns structured data, writes a requested artifact, or both;
- exposes progress through an optional callback/event interface, or leaves
  progress entirely to the CLI adapter;
- is synchronous or asynchronous, based on the underlying work.

Document resource ownership and expected lifetimes before adding caching.
Measure which data loads are expensive and whether they can safely be reused;
cache only where the lifetime, invalidation, memory use, and concurrent access
are understood.

### 3. Extract and adapt incrementally

Move orchestration out of selected command functions into application
operations. Keep Typer commands responsible for translating CLI options,
rendering progress/results, and converting expected application errors to
user-facing messages and exit codes.

Start with one fetch flow and one report flow as vertical slices. Then migrate
other commands based on the inventory. Preserve meaningful CLI behavior,
including validation, output formats, warnings, and failure semantics. Add
direct API tests as well as CLI tests for the adapters.

### 4. Establish companion-package APIs

Audit every mounted companion CLI and identify commands that rely on
`eve-argus` paths, settings, or context. For each required capability:

- prefer a documented Python API that accepts explicit settings/resources;
- move shared operation logic into the owning companion package, not into
  `eve-argus` by importing its CLI internals;
- keep mounted CLI commands as terminal entry points where they remain useful;
- record cross-package changes and minimum dependency versions.

Treat `eve-sd` storage under an `eve-argus` subdirectory as a configuration and
ownership question to resolve with that package's maintainers. Avoid making
the static-data API depend on a particular on-disk layout.

### 5. Decide whether market stores become separate apps

Do not split market history and market orders solely to obtain API boundaries;
first establish usable APIs and map current consumers, especially reports.
Then compare the costs and benefits of:

- keeping the stores owned by `eve-argus`;
- moving them to separate pfmsoft apps with independent settings and
  application directories.

If a split is justified, define database ownership, initialization and
upgrade/migration behavior, backups, settings discovery, and how reports
locate the stores before moving files or changing defaults. The static
database can be a shared read-only dependency, but its release/snapshot
consistency must be explicit.

Decide ESI cache ownership separately from database ownership. Inspect
`eve-link` cache persistence, locking/concurrency behavior, invalidation, and
the data duplicated by multiple instances before choosing a shared or
per-app cache. Prefer one explicitly owned cache if safe sharing is supported;
otherwise document the expected duplication and lifecycle of separate caches.
Do not share SQLite connections across independently managed app lifetimes.

### Proposed public API for the split market apps

Treat these as Python application APIs, not as APIs that expose database
connections or reuse Typer command functions. Confirm package names and exact
types during implementation, but preserve these boundaries:

- Publish the API from each package's top-level namespace (provisionally
  `pfmsoft.eve_market_history` and `pfmsoft.eve_market_orders`). Export typed
  settings, request/result models, and an application/session entry point;
  keep storage and implementation modules private.
- Each app owns its settings, application directory, market database, and
  lifecycle. A market-history app owns history storage; a market-orders app
  owns order storage.
- Each app exposes typed fetch, read, and summary operations. Fetch is async
  and returns a structured outcome; read and summary operations return
  structured records/reports. They do not print, choose terminal formatting,
  or exit the process.
- Fetch requests include the selection and update policy needed by the
  operation (for example regions, type IDs for history, and freshness
  controls). They should not accept CLI contexts or make callers assemble
  low-level ESI clients and SQLite connections.
- Summary operations return report models. CLI and server adapters decide
  whether and where to serialize them as JSON, CSV, or another representation.
- Each app provides an explicit async application/session context that opens
  and closes its database and ESI resources. Reuse resources within that
  scope; do not share live SQLite connections between the two apps. Progress
  can be exposed through a typed optional callback/event contract, not a
  `Console` dependency.
- Static data is supplied through a small read-only provider/snapshot
  interface. A snapshot identifies its `release_id` and provides the static
  lookups needed for region/type selection and summaries. The interface must
  give a coherent view of static records and release-dependent derived data;
  consumers should not reach into `eve-argus`'s dynamic database to obtain
  derived market groups.

Illustrative usage (names are provisional):

```python
async with MarketHistoryApplication.open(
    settings, static_data=static_data_provider
) as history:
    result = await history.fetch(
        MarketHistoryFetchRequest(region_ids=(10000002,), type_ids=(34, 35))
    )
```

The market-history API should export corresponding fetch, query/read, and
summary request/result types. The market-orders API follows the same lifecycle
and result conventions with order-specific request/result models. Both may be
used by the CLI or by a future server without either caller needing to know
database table layouts.

#### Parent-managed static database mode

Have each market app's `Settings` explicitly select managed static data,
provisionally with `managed_static_data: bool`. In integrated `eve-argus`
deployments, enable it for both apps, pass the canonical static-data
configuration from the parent, and propagate the setting to
`EveSDSettings.managed_mode`. Do not let either child infer a private static
database location. In this mode:

- the market apps may read static data but must not initialize, download,
  synchronize, reset, roll back, or otherwise mutate it;
- the `eve-sd` public API and CLI enforce managed mode for their mutating
  operations, rather than relying only on market-app command hiding;
- the static-data provider opens a coherent read snapshot and coordinates
  with the parent's static-update lifecycle, including any release-dependent
  derived data required by market operations;
- a missing or invalid parent-provided static-data location is an explicit
  configuration error, not a reason to create a child-local database or fall
  back silently;
- static lifecycle commands are absent or fail clearly as unsupported in the
  child apps. `eve-argus` remains the sole update owner for that shared
  instance.

When the flag is disabled for standalone use, a market app may use a
documented app-local static database with normal `eve-sd` lifecycle
operations. The parent must use a separate managing configuration/API for
static updates; consumer settings in managed mode must not silently grant
themselves update authority. Make the mode and path visible in
settings/diagnostics so users can tell which app owns updates. Managed mode is
an application-level guard against accidental mutation, not a substitute for
appropriate filesystem permissions. Sharing means sharing the canonical
database/provider and update authority, not sharing open connections.

The `eve-sd` provider should own static database access, release identity,
snapshot consistency, and managed-mode enforcement. An `eve-argus` adapter
may add Argus-specific derived data and lifecycle coordination. The current
Argus snapshot combines `eve-sd` records with release-pinned derived
market-group data and a lifecycle lock; preserve that consistency without
requiring child apps to know Argus-private storage paths.

### Proposed `eve-sd` issue

**Status:** Proposal only; not filed. Keep this issue draft synchronized with
the refactor. Update its scope, acceptance criteria, and dependency/version
notes when implementation establishes the actual `eve-sd` API or reveals
additional shared-static-data requirements. Mark an item complete only after
the corresponding behavior is implemented and tested.

**Proposed title:** Add managed mode for shared static databases

**Problem:** `eve-argus` is expected to own updates to a static database shared
by its market-history and market-orders apps. Those apps still need read access
to static records, but must not independently initialize or change the shared
database. Hiding update commands in the market apps alone would not prevent
mutation through the mounted `eve-sd` CLI or its public Python APIs.

**Proposed scope:**

- Add an explicit `managed_mode` setting to `EveSDSettings`. A managed
  consumer receives an explicitly configured database location and can open
  read-only, release-pinned snapshots; it must not create a missing database
  or silently choose an app-local fallback.
- In managed mode, reject static-data lifecycle mutations through the
  `eve-sd` public Python API and CLI, including initialization, creation,
  synchronization, reset/replacement, and rollback. Return a clear,
  repository-standard error that identifies the managed-mode restriction.
- Keep read operations available in managed mode, including access to the
  active release identity. Provide a documented snapshot/context API whose
  lifetime and consistency rules allow readers to coexist safely with the
  managing app's update lifecycle.
- Keep update authority explicit. The parent `eve-argus` integration uses a
  managing configuration/API for update operations; a managed consumer must
  not be able to disable its own guard implicitly. Document that application
  mode is not an OS-level security boundary.
- Add focused tests for permitted reads, rejected mutations through both API
  and CLI entry points, missing/invalid configured paths, and snapshot/update
  coordination. Document the setting and behavior.

**Out of scope:** Moving Argus-specific derived market-group data into
`eve-sd`, choosing whether the ESI cache is shared, or implementing the
market-app APIs themselves. `eve-argus` remains responsible for adapting
Argus-derived data to the static snapshot and for deciding how its owner
coordinates updates.

**Refactor tracking checklist:**

- [ ] Confirm the `EveSDSettings.managed_mode` name and configuration shape
      with the `eve-sd` maintainers.
- [ ] Confirm all public mutation entry points and the read-only snapshot
      contract to include in the issue.
- [ ] File/update the `eve-sd` issue before depending on an unreleased API;
      record its issue reference and required minimum package version here.
- [ ] Update this issue draft as the implementation, tests, and integration
      expose new requirements; remove resolved items only when verified.

### 6. Add a future server adapter

Once application operations and lifetimes are clear, design a local-server
adapter that invokes them through explicit startup/shutdown or request-scoped
resources. Keep HTTP request/response models and server concerns outside the
domain layer. Define concurrency and long-running task behavior before
exposing operations that fetch substantial datasets.

## Decisions to resolve

- Which initial operations are required by both the CLI and the server?
- Which data loads are expensive enough to merit reuse, and what invalidates
  them?
- Should progress be an application event/callback contract or only a CLI
  concern?
- Which companion-package APIs are missing, and who owns each change?
- Should the two market stores become separate apps, and what migration path
  preserves existing local data?
- What should the market apps' public request/result APIs be, and which read
  and summary operations are in their first release?
- What is the exact parent-managed static-data flag, how is its required
  provider/path supplied, and which static operations does it disable?
- What managed-mode settings and snapshot contract must `eve-sd` provide, and
  what package version will expose that contract?
- Where should the coherent static snapshot and release-dependent derived
  data API live?
- Can multiple apps safely share the `eve-link` cache, or should each own its
  own cache?
- How should the shared static database's release and path be selected?

Record each decision with its rationale and revisit it only when new evidence
changes the trade-off; avoid blocking the initial API extraction on decisions
that are not yet needed.

## Completion criteria

- The selected application operations can be called without constructing a
  Typer context or importing CLI modules.
- CLI commands remain thin adapters and retain their documented user-visible
  behavior.
- Resource open/close ownership is explicit and tested, including failure
  paths; reuse does not leak connections or rely on process-global state.
- API tests cover successful results and representative validation/failure
  cases; CLI tests cover option-to-operation translation and presentation.
- No command that needs a reusable companion capability depends on another
  package's CLI internals or on an undocumented `eve-argus` directory layout.
- In parent-managed mode, both market apps read the configured shared static
  snapshot and cannot mutate it or silently create a private fallback;
  `eve-sd` enforces the same restriction through its public API and CLI.
- Any data-store split has a documented migration/upgrade strategy and tested
  behavior before it becomes the default.
- The resulting package boundaries support a future server adapter without
  requiring a second implementation of application logic.
