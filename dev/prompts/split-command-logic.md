# Refactoring CLI logic for reusable application APIs

## Status: completed

The original command-logic extraction is complete. Typer commands remain the
terminal adapters for option parsing, progress, presentation, output files and
exit status, while reusable application operations own fetch, report
collection, selection and static lifecycle behavior. No active implementation
work should continue from this plan.

The remaining questions moved to
[`application-architecture.md`](application-architechture/application-architecture.md), including:

- a curated project-internal entry surface for application capabilities;
- clearer code-section and resource ownership boundaries;
- criteria for Protocols, facades and private implementation modules;
- market-summary cache design and source revisions;
- a broader review of discoverability and maintainability for a reader
  returning to the project after time away.

Historical cache exploration and the detailed migration record remain below as
evidence for the completed refactor. They are not a second active backlog.

## Goal

Prepare `eve-argus` to support a future local web server by making application
capabilities usable through Python APIs, independently of Typer commands. Keep
the current CLI as a supported interface, implemented as a thin adapter over
those same capabilities.

This work should establish stable internal boundaries first. It does not need
to implement the web server or choose its HTTP framework.

Make the codebase easier to re-enter after time away. Each major capability
should be understandable through a small, intentionally documented entry
surface rather than requiring a reader to reconstruct its implementation from
scattered calls. “Public” in this plan means a project-internal contract:
callers should have a clear, limited interface even when that interface is not
published as a supported external Python API.

This is a navigability goal, not a requirement to abstract every module.
Prefer direct, local code when a boundary would only add indirection. Introduce
a protocol or façade only where it makes ownership or substitution explicit.
For each major section, document:

- the operations callers may use;
- their typed inputs, outputs, events and expected failures;
- who owns and closes resources;
- which implementation modules remain private details;
- the invariants and freshness/provenance contracts callers may rely on.

Protocols are appropriate for narrow collaboration boundaries such as static
snapshots, progress/event sinks, resource providers and cache backends. They
are not appropriate merely to separate one implementation class from one
caller. A protocol should earn its complexity by making lifecycle ownership,
testing, or alternate adapters clearer.

Additional navigability practices for this refactor:

- Keep a section's supported entry points together and easy to discover,
  preferably in its application or package boundary module.
- Keep CLI, storage, calculation and rendering dependencies flowing in one
  understandable direction. Avoid callers reaching through a façade into
  sibling implementation modules.
- Favor a small number of named, typed operations over many
  parameter-permutation helpers. Similar operations should share a request
  model only when their semantics are actually the same.
- Put behavior that must be kept in sync beside its contract: lifecycle
  invariants with the owner, calculation rules with the calculation entry
  point, and adapter policy with the adapter.
- Use short, current module and operation docstrings as a map of responsibilities;
  do not use documentation to apologize for code whose ownership is unclear.
- Provide one representative usage path and focused failure examples for each
  application boundary in tests or maintained documentation.
- Preserve local readability: short functions, descriptive domain names,
  explicit control flow, no hidden process-global state, and no clever
  metaprogramming unless the benefit is substantial.

## Resume handoff (2026-12-23)

The CLI-to-application API extraction and companion integration described in
the progress section are implemented. The `diskcache-oxide` dependency and
project skill are committed. The derived market-group cache prototype is
implemented and adopted: one Argus-owned cache root contains named caches,
while a small authoritative SQL state row identifies the active tenant,
release and derived-content hash. Market summary caches and the future server
are not implemented. Older starting-point observations, phase descriptions
and the superseded split-app/managed-mode proposals below are historical
context, not instructions to repeat completed migrations.

Continue remaining work in
[`application-architecture.md`](application-architechture/application-architecture.md). Do not select
additional work directly from this completed plan.

Last integrated validation on this machine: 1,306 passed with
`uv run --frozen pytest -q --ignore=tests/test_market_order_summary_performance_proof.py`.
The excluded test imports a missing experimental proof script. Repository-wide
formatting passed; Ruff reported 28 pre-existing violations in unchanged files.
Re-run relevant checks on the new machine rather than assuming this baseline
still applies. Python `>=3.15` is required. Ask before installing or syncing
dependencies; use the project `.venv` and `uv run --no-sync` once set up.
Use `dev/tmp` for scratch data.

Generated SDE models are tracked in `src/pfmsoft/eve_argus/eve_sde_msgspec`;
the previously populated local static database and local application settings
are not part of the repository handoff. On another machine, initialize and
populate its own database through `eve-argus static` commands before workflows
that need static data. Never copy credentials or assume local application data
is present. Direct `util eve-sd db` mutations bypass Argus lifecycle
coordination; prefer `eve-argus static sync`, and report actionable recovery
errors for detected inconsistencies. Concurrent out-of-band changes are not
guaranteed safe.

## Settled decisions

- Existing application data has already been deleted. This is a fresh-start,
  clean refactor: no legacy data/config migration, compatibility layers, or
  shims are required. This does not authorize deleting unrelated files.
- Embed `eve-link` under the Argus application directory using the family
  app pattern. The canonical static database location is defined by that
  embedded `eve-link` app's `eve_sd_settings`, not independently by Argus.
  This is a dedicated database for the embedded app, so sharing it with
  independently installed applications is not a requirement.
- Market history and market orders remain part of `eve-argus`; they will not
  be split into separate apps as part of this plan. Reusable Python APIs
  remain useful for the CLI and future server.
- The dedicated database and the decision to keep market functionality in
  Argus remove the original shared-app premise for an `eve-sd` managed mode.
- Package generated `msgspec` models and converters with Argus. Schema changes
  requiring new models also require updating affected Argus code and tests
  and publishing an Argus point release.
- Do not support older incompatible schemas after an Argus model update.
  `eve-sd` may roll back to retained releases, but Argus does not promise typed
  retrieval from those releases. Fail when loading invalid records with an
  error suggesting updating to the latest SDE release; do not silently switch
  models, fall back to untyped records, or automatically change the database.

## Original starting point (historical)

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

### Original family-app refactor observations (historical)

These observations describe the pre-migration state. Current implementation
and progress are summarized above and in the implementation progress section.

The `eve-link`, `eve-sd`, and `eve-auth` refactors provide newer examples for
this work. `eve-argus` now directly depends on `pfmsoft-eve-link>=0.5.0`;
`eve-link` depends on `pfmsoft-eve-sd` and `pfmsoft-eve-auth-manager` (the
`eve-auth` app). The current lockfile resolves these to 0.5.0, 0.6.2, and
0.5.3 respectively. Record versions again when implementation begins rather
than assuming these remain current.

The local family-app source shows the following integration patterns:

- `eve-link` exposes `EveLink`, `EveLinkSettings`, `get_settings()`,
  `initialize_settings()`, and async `create_eve_link()` as public APIs. Its
  settings include owned `eve_sd_settings` and `eve_auth_settings` snapshots.
- `eve-sd` separates side-effect-free settings resolution from initialization
  and offers settings-driven client/database factories, as well as a
  lower-level `SdeDatabase` API.
- The [pfmsoft namespace project template](https://github.com/DonalChilde/pfmsoft-namespace-project-template)
  is a starting point for family-app layout, settings, logging, reusable CLI
  composition, tests, and documentation. Adapt its examples to actual needs
  rather than copying all template machinery.

The existing Argus `EveArgusResources` still imports the former `EsiLink` and
`SimpleRequests` names, which the inspected `eve-link` public exports do not
provide. Audit the entire integration against the installed versions; a
dependency declaration alone does not establish compatibility. Rework Argus to
use the new public APIs, preserving request, authentication, rate-limit, and
error behavior, and verify it with targeted tests. Avoid planning around the
former API or assuming the current source already runs against it.

The earlier proposed `EveSDSettings.managed_mode` is not a current requirement
or an available feature. The historical issue draft below records the former
shared-database proposal; do not assume a settings flag enforces mutations.

EVE Online's revised static-data distribution provides schemas and incremental
updates. Adapt Argus's import and update workflow to the new `eve-sd`
capabilities rather than maintaining a separate implementation of the old
distribution format.

Argus now includes externally maintained snippets and their tests under
`src/pfmsoft/eve_argus/snippets` and `tests/pfmsoft/eve_argus/snippets`.
Their presence does not mean settings have already migrated: Argus still uses
Pydantic settings and initializes files and directories from `get_settings()`.
The family-app template illustrates the target `python-dotenv` and `msgspec`
settings pattern.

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
5. **Refactor cleanly without legacy compatibility.** Use the fresh-start
   decisions above; do not add old-interface shims or migration machinery.
   Preserve data integrity in the new implementation.
6. **Keep boundaries proportionate.** Prefer Python APIs between packages we
   control. Use subprocess/CLI integration only where a package lacks a
   suitable API and cannot reasonably expose one.
7. **Optimize for re-entry.** A reader should be able to find a capability's
   supported entry points, contracts and resource owner without reading its
   whole implementation. Keep that surface intentionally small and make
   implementation modules private in practice. Add protocols only when the
   contract prevents real coupling or enables a meaningful substitute; do not
   trade scattered concrete code for scattered abstractions.

## Proposed phases

### Implementation progress

- Settings now use strict `msgspec` configuration and `python-dotenv` bootstrap,
  with side-effect-free resolution and explicit child initialization.
- The canonical static-data path now comes from the embedded `eve-link`
  settings tree; no separate Argus static path is configured.
- CLI startup, version/help, and embedded `eve-sd` database/model-export
  commands now work against isolated test application directories.
- Fetch operations and corporation report name resolution now use the
  `EveLink` job/result API. Their callers and regression tests have been
  migrated without compatibility shims.
- The user generated and supplied models/converters for SDE release
  `20261217T111834Z` (build `3857798`) at
  `src/pfmsoft/eve_argus/eve_sde_msgspec`. Static/report/export consumers now
  import this package directly. Compared with the previous generated package,
  only release metadata/formatting changed; record shapes are unchanged.
- Focused bootstrap/settings/static tests and report/export regression tests
  pass. Invalid generated-record validation recommends the latest SDE;
  mismatched derived caches recommend `eve-argus static sync`.
- Earlier integrated validation: 1,219 tests passed with
  `uv run --no-sync pytest --ignore=tests/test_market_order_summary_performance_proof.py`.
  The excluded experimental acceptance tests reference a missing proof script
  and remain an unrelated baseline failure. Changed Python files pass Ruff;
  application/test formatting and `git diff --check` pass.
- The obsolete generated-model package has been removed. Test scratch files
  belong under the existing ignored `dev/tmp` directory, not elsewhere in
  the worktree.
- The user reports that the integrated app's static database is now populated.
- The history-summary vertical slice now has a presentation-independent
  application operation with release-pinned reads, typed results and progress
  events. The CLI remains responsible for rendering and file output.
- PI operations now has a reusable collector for stored regional orders,
  optional history, and one static release; the CLI retains warnings, HTML
  rendering, output-path checks, and file writing.
- Regional and system price summaries now have a reusable collector with
  typed preparation and progress events. The CLI preflights all output paths
  before order books are read and retains rendering, warnings, and file writing.
- Hub trades now has a reusable collector over shared hub-snapshot selection.
  It releases the static lifecycle lock before matching and returns structured
  reports; CLI preflight, progress, rendering, and warnings remain at the edge.
- Station trades now has a reusable collector returning structured reports and
  history availability. Synchronous events preserve output preflight, warnings,
  and progress while collection owns the pinned snapshot and history connection.
- Scrapmetal now has a reusable collector returning hub deals, price points,
  and history availability. Preflight and progress remain synchronous events;
  presentation and stale-data warnings remain in the CLI.
- Industry now has a reusable collector for stored inputs, selection, and
  production estimates. Snapshot ownership and timing remain explicit;
  presentation and stale-source warnings remain in the CLI.
- Corporation blueprints now has a two-stage application API: preparation
  preflights and releases the static snapshot before name enrichment using a
  caller-owned `EveLink`. The CLI retains output and resource ownership.
- Corporation jobs now follows the same two-stage resource and preflight
  contract, with structured results and CLI-owned output.
- Universe prices, industry indices, corporation blueprints, and corporation
  jobs now have caller-owned-resource fetch APIs returning update outcomes and
  newly stored record counts. CLI presentation and credential defaults remain
  outside the application layer.
- Static lifecycle operations now have reusable typed APIs that preserve the
  dynamic lock, staged reset, cache rebuild, and partial-publication errors.
  CLI-specific source warnings and JSON/progress output remain in Argus's CLI,
  without importing `eve-sd` CLI helpers.
- Export collection was reviewed: reusable release-pinned typed records and
  derived groups already exist via `open_snapshot`; the remaining row shaping
  is export presentation. No additional public export API is needed until a
  consumer requires that specific enriched shape.
- The standalone CLI supplies the same nested settings snapshots to mounted
  companion CLIs. `util eve-sd db` still exposes direct mutations, including
  sync, rollback, and retention; those bypass Argus lifecycle coordination.
  A dedicated database does not eliminate this internal consistency concern;
  keep the limitation documented without assuming managed mode is its remedy.
- Market-order fetching now has an async application operation over
  caller-owned `EveArgusResources`, returning per-region results and optional
  typed progress events. It processes unique regions in order and stops after
  a failed update or missing response. The CLI owns selection-file validation,
  resource lifetime, terminal reporting, and exit status.
- Explicit market-history fetching now has a caller-owned-resource operation
  for ordered regions and a shared set of type IDs. It exposes typed progress
  events, per-region results, and aggregated totals; failure budgets remain
  regional and cancellation waits for worker cleanup. The CLI now invokes this
  operation. Release-pinned static selection and active-type discovery now
  have reusable Python APIs for explicit, validated, active, market, industry,
  and scrapmetal modes. `fetch_selected_market_history()` now orchestrates
  regional selection, active discovery, and fetching, returning results and
  discovery failures with typed progress events. The CLI owns resource lifetime,
  terminal progress, and failure reporting. Discovery `ValueError`, `OSError`,
  and `RuntimeError` failures are reported per region; other exceptions
  propagate instead of being treated as recoverable discovery failures.
- Derived market groups now use one Argus-owned `Caches` root with a named
  `derived-market-groups` child cache. The dynamic database retains only the
  authoritative tenant/release/content identity, while complete values use a
  versioned, pickle-free encoding. Lifecycle operations eagerly validate and
  publish; readers recalculate only after a newly validated cache miss.
  Same-release reset validation, stale-release detection, corrupt entries and
  cache-write outages are covered. A synthetic 2,127-group benchmark measured
  6.78 ms cache open, 2.44 ms initial set and a 6.05 ms median warm load,
  comparable to the previous 6.02 ms warm load while avoiding the 0.419 s
  on-demand rebuild path after a process restart.
- Integrated validation: 1,306 tests pass when excluding the unrelated
  missing performance-proof script. Repository-wide formatting passes;
  repository-wide Ruff reports 28 pre-existing violations in unchanged files.
  Targeted lint, type checks and diagnostics pass for the cache changes.
- Market history and orders remain in Argus; the future server adapter remains
  later work.

### Early prerequisite: working embedded static-data CLI and generated models

Before migrating typed static-data consumers, restore enough of the Argus CLI
to use the embedded `eve-sd` commands with the new family settings and context
contracts. This is an early, bounded integration milestone, not a requirement
to complete every fetch/report refactor first.

- Fix startup, command registration, and obsolete imports that prevent the
  embedded static-data commands from running. Ensure their configured database
  path and settings come from the host's coherent child settings.
- Make the embedded CLI usable to download/synchronize the required datasets
  into the selected `eve-sd` store and export `msgspec` models and converters
  from its stored schemas. Verify the actual embedded command path rather than
  testing only the standalone `eve-sd` executable.
- Generate and review the required models from a known release, place them in
  the agreed Argus package location, and verify imports and conversion of
  representative records. Existing generated artifacts are not proof of
  compatibility with the newly selected schemas.
- Do not migrate typed record retrieval until those generated models and
  converters are available and validated. Do not substitute loosely typed
  dictionaries or handwritten copies as a shortcut.

Validate command wiring with mocked external services and controlled fixtures.
Use the working embedded CLI for the actual dataset/model preparation when
undertaking implementation, with explicit destination and overwrite policy.
Use Argus's coordinated lifecycle for updates that affect its derived cache;
the mounted companion CLI does not currently enforce that coordination.

### 1. Inventory command responsibilities

Current inventory (CLI options, output paths, and presentation remain adapter
responsibilities throughout):

| Group                                                                                                      | Application work and dependencies                                                                                                              | Remaining extraction candidates                                                                                |
| ---------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| Fetch: market history and orders                                                                           | Network updates over caller-owned resources; static selection for history. Typed operations now exist.                                         | Other adapters can consume the operations; no further extraction solely for symmetry.                          |
| Fetch: universe prices, industry indices, corporation blueprints and jobs                                  | Caller-owned-resource APIs return ESI update outcomes and new record counts. CLI resolves credential defaults and reports outcomes.            | Reuse the operations in future adapters.                                                                       |
| Reports: history summary, PI operations, price summaries, hub trades, station trades, scrapmetal, industry | Read stored data and a release-pinned snapshot; typed collection APIs exist. CLI handles files, warnings, and formatting.                      | Reuse the collectors in future adapters.                                                                       |
| Reports: corporation blueprints and jobs                                                                   | Two-stage APIs prepare release-pinned input and enrich with a caller-owned link. CLI handles output and owns its link.                         | Reuse the collectors in future adapters.                                                                       |
| Export: types and market groups                                                                            | Commands use `open_snapshot` for typed release-pinned records; remaining shaping and file writing are export presentation.                     | Add a structured enriched export only for a demonstrated consumer.                                             |
| Static                                                                                                     | Application operations coordinate `eve-sd` releases and derived-cache rebuilds under the dynamic write lock.                                   | Reuse the operations in future adapters and retain Argus as update authority.                                  |
| Util and market                                                                                            | Util mounts companion CLIs with nested settings; direct embedded eve-sd mutations bypass Argus coordination. Market currently has no commands. | Keep the direct-mutation limitation explicit; address lifecycle coordination separately from database sharing. |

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

Use the refactored family apps and template as prior art for new package
structure, public APIs, configuration, and CLI composition. Audit the
`eve-link` integration and every mounted companion CLI, including their
settings/context keys and initialization ownership. Identify commands that
rely on `eve-argus` paths or context. For each required capability:

- prefer a documented Python API that accepts explicit settings/resources;
- move shared operation logic into the owning companion package, not into
  `eve-argus` by importing its CLI internals;
- keep mounted CLI commands as terminal entry points where they remain useful;
- record cross-package changes and minimum dependency versions.

Embed `eve-link` in a subdirectory of the Argus application directory. Its
settings resolve the owned `eve_sd` child directory and canonical static
database path. Use that resolved configuration throughout Argus instead of
independently defining an Argus-private static path.

#### Migrate to the new `eve-link` request API

The change is more than renaming imports. Argus currently calls
`EsiLink.make_request()` with an `EsiSchema` and interprets legacy
`EsiResponse`/`FailedEsiResponse` objects in its fetch, validation, and
update layers. The refactored
[`eve-link` API](https://github.com/DonalChilde/pfmsoft-eve-link/blob/main/docs/making-requests-api.md)
uses a settings-driven `EveLink` facade and asynchronous jobs. Audit all
consumers and adapt them together; do not retain a partial compatibility shim
as the final design.

- Resolve child settings and use `await create_eve_link(settings)` for the
  standard facade. Explicitly own and close the facade and each job with
  async contexts. Reuse a facade only within its supported single-event-loop
  lifetime; distinguish factory-owned resources from caller-injected backends.
  The factory initializes local cache/rate-limit resources, but schema and
  auth storage access are lazy.
- Construct new `EsiRequest` values with the selected compatibility date,
  operation parameters, and authorization where required. `EveLink.run()`
  accepts single requests or batches and returns a job whose `results()` stream
  yields correlated `EsiResult` values in completion order. Use the submitted
  request, input index, or `user_data` for correlation rather than relying on
  output order. Schema selection and pagination are handled by `eve-link`;
  verify the expected behavior for each operation instead of rebuilding them
  around the old schema argument.
- Interpret `EsiSuccess` and `EsiFailure` explicitly, including warnings and
  structured error details; distinguish a request failure from a job-level
  failure, cancellation, or incomplete stream. Never store failed or partial
  results as successful data. Map response data, UTC `received_at` and
  `expires_at` values, and cache status into Argus's validation, expiry, and
  persistence contracts. Define explicit behavior for unavailable timestamps
  instead of inventing expiry or acquisition times.
- Update authenticated corporation requests: the new request authorization
  identifies a character and credential **name**, whereas Argus currently
  passes a character ID and credential UUID. Replace the old configuration
  and call sites with the new contract. No legacy credential/default mapping
  is needed for the fresh start; never silently select a different credential.
- Review bulk history and order fetch scheduling, progress, failure limits,
  retries, and cancellation against the job API. `eve-link` provides bounded
  concurrency, X-Pages aggregation, caching, and persistent rate-limit
  coordination; do not duplicate them without a measured or functional need.
  Per-facade scheduler limits are not automatically shared across separate
  instances; decide ownership before choosing shared or separate caches and
  rate-limit state.
- Preserve and test update-if-expired behavior, empty successful responses,
  endpoint validation, metadata, report inputs, partial batch failures,
  authentication errors, pagination failures, cancellation, and resource
  cleanup. Mock external dependencies and cover both single-request and batch
  flows, including out-of-order results.

Verify signatures, supported models, and dependency versions against the
installed `eve-link` release when implementing; update this section if its
public API changes.

#### Settings and maintained snippets

**Target:** Match the configuration architecture used by the refactored
`eve-link`, `eve-sd`, `eve-auth`, and the namespace template for Argus.
The source examples are
[`eve-link` settings](https://github.com/DonalChilde/pfmsoft-eve-link/blob/main/src/pfmsoft/eve_link/settings.py),
[`eve-sd` settings](https://github.com/DonalChilde/pfmsoft-eve-sd/blob/main/src/pfmsoft/eve_sd/settings.py),
[`eve-auth` settings](https://github.com/DonalChilde/pfmsoft-eve-auth-manager/blob/main/src/pfmsoft/eve_auth_manager/settings.py),
and the [template](https://github.com/DonalChilde/pfmsoft-namespace-project-template).
The following describes the common target, not a claim that every app has
identical error handling or command names.

- Resolve the application directory, highest priority first, from an explicit
  Python argument or standalone CLI `--application-directory`, the app's
  `PFMSOFT_EVE_ARGUS_APPLICATION_DIRECTORY` process variable, that variable in
  `.env.dev`, then `.env` in the current working directory, and finally the
  platform-specific app directory. Use `python-dotenv` only for this bootstrap
  value; do not load unrelated settings or mutate the process environment.
  Expand and resolve the selected path and report invalid paths explicitly.
- Place user-editable settings in `config.toml` inside the application
  directory. Define an application-owned `msgspec.Struct` schema with strict
  conversion and rejection of unknown keys, and keep it consistent with a
  packaged `default_config.toml`. Load validated defaults when config is
  absent; malformed, inaccessible, or invalid existing config must fail
  explicitly, not be replaced or silently defaulted.
- Expose a typed runtime settings snapshot distinct from the user-editable
  schema. `get_settings()` resolves and validates without creating files or
  directories. A separate explicit initialization operation creates needed
  directories and missing default config without replacing existing config,
  then reloads the effective settings; its ownership and side effects must be
  documented.
- The standalone CLI owns settings initialization and logging setup.
  Embedded reusable command apps receive the host's resolved settings through
  the appropriate `SETTINGS_KEY` in the Typer context and do not initialize
  an independent application or logging configuration. Argus owns its
  `eve-link` child settings; `eve-link` in turn owns its `eve-sd` and
  `eve-auth` child settings. Initialize each through its public API and pass
  the coherent child snapshots to mounted commands rather than resolving
  duplicate child directories independently.
- Follow `eve-link`'s configuration-management example where useful:
  initialization preserves existing files, and an explicit reset protects the
  old config with a backup and confirmation. Configuration management must
  not reset market data, static data, credentials, or caches. Ensure recovery
  from malformed configuration remains possible without normal startup
  needing to parse it first.
- Reuse the added `toml_config` snippet for applicable file lifecycle
  operations and `user_agent` for the application/dependency identity chain.
  Evaluate the other added snippets for directly relevant existing behavior;
  do not replace working code simply because a snippet exists.
- Treat the snippets and their tests as externally maintained copies. Preserve
  their source/version metadata, avoid local modifications, and propose any
  needed changes to their upstream maintainer rather than forking behavior
  silently.
- Replace the old settings layout with the family target directly; no legacy
  dotenv/TOML migration or compatibility loader is required. Define new
  configuration fields against `eve-link`'s current scheduler contract rather
  than treating old rate-limit fields as equivalent.
- Declare dependencies directly when imported. Review actual remaining uses
  before removing Pydantic: it is also used outside settings. Ask before
  installing or removing packages, including via dependency synchronization.

Family implementations differ in details such as empty/bare dotenv values,
interpolation, immutability of the settings dataclass, and the precise
configuration utility command layout. Review those differences and select
explicit behavior rather than claiming they are uniform. In particular,
`eve-link` rejects a bare application-directory value while `eve-auth` and
`eve-sd` can fall back to the platform default.

After Argus is stabilized, compare configuration across the pfmsoft family
and standardize settings patterns as much as practical. Treat that as a
separate follow-up: record Argus's chosen behavior and any observed differences
now, but do not block this refactor on a family-wide redesign.

Add focused tests for every precedence level and chosen empty/bare-value
behavior, strict validation, side-effect-free resolution, initialization
without overwriting user configuration, reset/backup if provided, updated
dependent call sites, child settings propagation, and any changed User-Agent
integration.
Update maintained configuration and CLI documentation when implementing.

#### Static-data migration, generated models, and storage

Inventory each static dataset Argus reads and its use by fetches, selections,
exports, reports, and derived data. Map the existing import, update, rollback,
and release-pinning flow to the new `eve-sd` APIs, including their treatment of
incremental updates. Let `eve-sd` own source-data retrieval and storage instead
of recreating its import/update mechanism in Argus.

Use the schema-generated models and converters provided by `eve-sd` for
third-party apps instead of maintaining handwritten source-record models.
The supplied generated `msgspec` package now lives under
`src/pfmsoft/eve_argus/eve_sde_msgspec`; replace imports of the previous
`esd/eve_sde_msgspec` package and identify which existing models are
generated, handwritten source-record representations, or Argus-specific
domain/derived models before changing them. Do not remove domain models merely
because they are based on static records.

Define a reproducible generation and update workflow:

- Complete the early embedded-CLI/model-generation milestone before adapting
  typed static-data consumers.
- Generate the datasets and format Argus actually needs from a known
  `eve-sd` release/schema and package the generated models/converters with
  Argus. Record the source release, build, and dependency/tool version.
- Use generated `msgspec` converters where validated records are required.
  They validate against generated types and supported constraints, not the
  complete JSON Schema; `eve-sd` sync itself does not perform that conversion.
  Account explicitly for optional/missing fields, unknown fields, and schema
  changes.
- Validate records using the packaged generated converters. On invalid
  records, report the dataset/release and validation failure with guidance to
  update to the latest SDE release. Exercise representative datasets and use
  `eve-sd`'s model exercise capability where appropriate. Coordinate generation
  and exercise with release retention.

As upstream schemas change, regenerate affected models and update Argus's
consumers and tests, and publish an Argus point release. Older incompatible
schemas are not supported by the updated Argus, even if `eve-sd` can roll back
to their releases. Do not require exact release-ID equality for records that
still validate against the packaged models. The datasets
Argus actually uses may change infrequently, but verify that rather than
assuming it. Distinguish record-only incremental updates from schema changes:
new records do not by themselves require model regeneration, while an
incompatible schema change must not silently activate unsupported typed reads.

Evaluate whether Argus needs an additional custom static-data database or
whether the `eve-sd` store is sufficient. The embedded `eve-sd` database
(normally `eve_link/eve_sd/sde_db.sqlite`) is accessed through `SdeDatabase`;
Argus also
stores derived market-group paths and memberships, tagged with their source
release, in the dynamic database. Do not treat either as proof that a second
full copy of static data is needed. Compare:

- querying the `eve-sd` store directly and deriving relationships on demand;
- caching only Argus-specific derived data in memory or in an Argus-owned
  store;
- maintaining an additional custom store only if measured requirements
  justify it.

Measure representative startup, lookup, rebuild, and memory costs. Compare
query capability, data duplication, update complexity, release consistency,
and reuse by Argus market operations. For any retained cache, define its
owner, release identity, invalidation/rebuild, failure recovery, and
coordination with sync, rollback, and retention. Initialize or rebuild the
selected stores directly for this fresh start; no legacy data migration is
required.

Measurement on 2026-12-23, using the locally configured release
`20261217T111834Z` (2,127 market groups, 54,147 types): a read-only static
database open and release lookup took 0.57 ms. Building the derived cache in
an in-memory dynamic database took 0.504 s without tracing; loading it took
6.02 ms. Re-reading and deriving the same data without storing it took 0.419 s.
A 1,000-iteration in-memory group lookup averaged 0.03 µs versus 16.14 µs for
an individual raw eve-sd group lookup; these are different operations because
the raw record lacks the full derived path and membership. The in-memory
dynamic schema plus cache occupied 488 KiB. A traced rebuild peaked at
377 MiB of Python allocations; a separate process holding both rebuilt and
re-derived data reached 463 MiB peak RSS. These are warm local measurements,
not latency guarantees; tracing adds overhead. The source database was opened
read-only and no application database was modified.

The current implementation retains the small Argus-owned, release-tagged
derived cache: it provides complete paths and memberships without loading and
deriving all types per report, at the cost of coordinated rebuilds and
recovery when publication partially succeeds. Argus owns invalidation under the
static lifecycle lock; sync, rollback, and staged reset rebuild or validate it.
The `diskcache-oxide` evaluation below may supersede this storage choice; it is
not yet implemented. An independent full static-data copy is not justified by
these measurements.
Revisit the cache decision with representative concurrent workloads before
introducing a long-lived server cache.

Test initial import, unchanged and changed datasets, sync, rollback, generated
record conversion, incompatible schemas, and derived-data consistency using
controlled fixtures; test the affected fetch, export, and report behavior
against the chosen storage design.

#### Proposed `diskcache-oxide` use

Argus now directly declares `diskcache-oxide>=0.5.8`. Its presence is not
evidence that Argus uses it yet. Evaluate the following candidates before
replacing any working implementation; cache only reproducible results, not
authoritative data or coordination state.

| Candidate                                           | Evidence and priority                                                                                                                                                                                                                                                            | Required key and constraints                                                                                                                                                                                                                     |
| --------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Derived market groups                               | Implemented first prototype. `static/derived_market_groups.py` computes full paths and direct published-type memberships; many reports and exports load the same result. The bulky SQL map is replaced by the disposable named cache while authoritative identity remains in SQL. | Source database/tenant, release and immutable derived-content identity, plus derivation, model and serialization version. Use one complete value per source identity, or otherwise publish atomically.                                            |
| Validated static records or reusable static indexes | Investigate after measuring. Several collectors repeatedly convert the `types` dataset; industry and selection also read blueprints and other datasets. Caching a narrowly useful index may save conversion, but large values can increase memory, decoding time and disk usage. | Include source-content identity, dataset, publication filter, projection, converter/model schema and index version. Never bypass required validation or present stale data as current.                                                           |
| Market-order summaries                              | Priority cache candidate. `dynamic/read.py` calculates summaries from a stored response; industry calculates them for multiple products and hubs. Evaluate repeated use and shared calculation paths before implementation.                                                  | Include stable source-database identity and immutable response identity/content, type, system or location, filter factor and algorithm version. Verify response replacement, deletion, database recreation and ID reuse cannot hit an old entry. |
| Market-history summaries                            | Priority cache candidate. `market_history/read.py` and multiple reports derive summaries from stored history. Preserve each caller's distinct date-window and provenance behavior; measure repeated demand and costs.                                                           | Include source-database identity, reliable region/type data revision, resolved date window and calculation version. History can incorporate records from multiple responses; one latest response ID alone is not sufficient.                       |
| Full reports and PI planning                        | Do not persist by default. These depend on market/history snapshots, options, time or user input; PI planning already uses short-lived in-memory memoization.                                                                                                                      | Consider only with measured repeated demand and a complete key for all source identities, options, time-sensitive inputs and algorithm version. Keep current per-operation memoization otherwise.                                                |

`eve-link` already owns its HTTP cache; do not share its directory or duplicate
that cache. Stored ESI snapshots, static source records, credentials, lifecycle
locks, update status and other authoritative state are not disposable cache
entries.

**Market-summary cache design**

- Cache calculated summary values, not the authoritative market data, report
  output, freshness decisions or caller-specific warnings. Use separate
  namespaces and versioned, complete keys for history and orders; a cache
  miss or unavailable cache recalculates from the authoritative store.
- For history, resolve the requested start and period to actual dates before
  lookup; an omitted start depends on stored response information, and
  industry selects its latest completed date before a supplied cutoff.
  Include region, type, exact date window and all result-affecting inputs.
  A summary can draw records and metadata from multiple responses, so identify
  the complete relevant source state, including backfills, replacements,
  removals and changed receipt/expiry metadata. Establish a revision that is
  updated transactionally with writes or another verified identity; a maximum
  timestamp, latest response ID, or cache TTL alone does not establish this.
- For orders, include database/source identity, response identity or content,
  type, scope and filter factor, and verify that source identity changes for
  replacements, deletion and database recreation. Preserve the distinction
  between a missing buy or sell side and a missing cache entry.
- Read the source revision and data consistently during concurrent updates.
  Ensure stale cache entries cannot mask changed or missing source data,
  invalid options, or existing errors. Preserve timestamps and provenance,
  missing-day and zero-volume behavior, decimal precision and current
  source-specific freshness policies; recompute time-dependent freshness for
  each report.
- Prototype common calculation boundaries without forcing existing callers
  with different semantics into one interface. Test warm hits, cold misses,
  source updates and backfills, changed options and windows, database
  replacement, expiration, failures, concurrency and result parity. Benchmark
  end-to-end report workloads and serialization costs before adoption.

**Cache model and serialization choices**

Consider `msgspec.Struct` for frequently cached, structured values: derived
`DerivedMarketGroup` entries, `HistorySummaryRecord` and `OrderSummaryRecord`
or a small envelope containing optional buy/sell summaries. Existing SDE
records are already generated `msgspec.Struct` models. Retain dataclasses
where they suit application/report behavior; do not convert the whole project
just to use the cache. Decide per candidate whether changing an existing
public model or introducing a cache-specific representation is simpler and
avoids unnecessary conversion.

The installed `diskcache-oxide` 0.5.8 does not automatically accept an
unregistered `msgspec.Struct` as a cache value with `pickle=False`. A local
probe confirmed that explicitly encoding a struct as `msgspec` MessagePack
bytes and decoding it with its type round-trips a `Decimal` and tuple; the
same approach also round-tripped a dataclass. Alternatively, the library
supports custom registered encoders/decoders. Use a typed, versioned codec,
register any custom types consistently in every process, and keep pickle
disabled. Cache keys must still be supported primitive or tuple key types, not
struct instances.

Do not assume `msgspec` structs are automatically faster for this workload:
benchmark end-to-end encode, cache set/get and typed decode for representative
market summaries and full market-group maps against dataclasses and supported
built-in representations, including memory and cold/warm paths. Check the
behavior of nested models, optional sides, decimals, tuple fields, and large
values. Compare usability and call sites too: frozen, keyword-only structs
are possible, but dataclass-specific `asdict`, `fields` and `replace` callers
need explicit changes, and construction is not a substitute for validating
untrusted input. Preserve observable equality, defaults, errors, rendering and
public API behavior; test real-cache round trips, incompatible versions and
relevant callers before converting a model.

**First prototype: derived market groups**

1. Define one Argus-owned cache root on local storage and register each
   concern as a named `Caches` entry (for example, `derived-market-groups`).
   Keep each named cache in a child directory with its own policy while sharing
   one configured application root. Do not share that root or a cache directory
   with `eve-link`. Open and close an explicitly scoped registry handle. Start
   with a plain `Cache`; measure before considering `FanoutCache`. Set a short
   lock timeout, bounded size, expiration and eviction policy for rebuildable
   entries. Maintenance removes expired or size-evicted entries, not entries
   merely because an SDE release is no longer active. Do not copy the HTTP
   cache's policy blindly.
2. Obtain a coherent, pinned static snapshot, look up a key identifying its
   source and derivation version, and on a miss validate source records, derive
   the complete result and publish it as one cache value. Serialize explicit
   built-in values or use registered types consistently in every process;
   do not enable pickle. Verify round trips using a real cache, not only a
   `NullCache`.
3. Keep a small authoritative source-identity row in the Argus dynamic
   database, separate from the bulky disposable cache value. The row records
   the tenant, active release and immutable derived-content identity; cache
   entries include those values plus derivation, model and serialization
   versions. Do not rely on release ID alone: reset or replacement may present
   different data under the same ID. Prefer verified immutable source dataset
   content
   identities if `eve-sd` exposes them; otherwise design and test a durable
   database-generation identity or another reliable invalidation mechanism.
   A best-effort cache delete or generation stored only in an evictable cache
   is insufficient. Preserve the existing staged-reset validation contract,
   or explicitly decide and document a changed validation policy before
   replacing it.
4. Preserve source/release consistency through sync, rollback, reset and
   retention, including readers already in progress. The cache's own atomic
   operations do not lock `eve-sd` or coordinate the dynamic database.
   Mounted `util eve-sd db` mutations currently bypass Argus's lifecycle
   lock: account for those paths or continue to document their limitation;
   do not claim a cache key makes concurrent uncoordinated mutation safe.
5. Decide when validation occurs. Today create builds and validates derived
   data, sync/rollback rebuild it when the release changes, and reset
   validates staged data before publication. Lazy cache fills could defer
   errors until the first reader;
   retain update-time guarantees unless an intentional behavior change is
   agreed. Ensure incompatible source records still fail with release,
   dataset and update guidance, including when a cached value exists.
6. Define cache outage, corrupt-entry and write-failure behavior explicitly.
   For rebuildable data, the library's `durable=True` can log operational
   failures as misses; only fall back to a newly validated derivation, never
   stale data. Surface diagnostics through logging and do not suppress
   programming, unsafe-serialization or source-validation errors. Constructor
   and administrative failures can still raise. If avoiding duplicate cold
   builds is necessary, measure first and use a separate non-durable,
   non-evicting coordination mechanism with bounded failure recovery; never
   treat an evictable or `NullCache` as a lock.
7. Benchmark warm reads, cold derivation, serialization, cache footprint,
   memory and concurrent CLI/server-like workloads against the existing
   6.02 ms cache load and 0.419 s on-demand measurement. Include cache-open
   overhead for short-lived CLI processes. Adopt the replacement only if it
   simplifies the lifecycle without unacceptable regressions.
8. Add focused tests for hits and misses, version/source changes, expiration,
   cache outages and corrupt data, concurrent cold requests, rollback,
   same-release replacement, schema incompatibility and lifecycle races.
   Use isolated cache directories and fake clocks where appropriate. Update
   CLI/API documentation and remove the old tables and eager-cache code only
   after the replacement preserves the agreed contracts. No compatibility
   layer is required for this fresh-start refactor.

### 5. Keep market functionality in Argus

Market-history and market-order stores, settings, and operations remain owned
by `eve-argus`. Preserve their reusable typed APIs and explicit resource
lifetimes so the CLI and a future server can invoke the same functionality.
Separate market applications, settings, static-data providers and release
coordination between them are not goals of this plan.

### Historical proposal: public APIs for split market apps

**Status:** Superseded. The user decided not to split these functions into
separate applications. The following prior proposal is retained only as
historical context; its package names, app lifecycles, provider and API
requirements are not active implementation work.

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
- If static data is supplied through a provider, use a small read-only
  provider/snapshot interface. A snapshot identifies its `release_id` and
  provides the static lookups needed for region/type selection and summaries.
  The interface must give a coherent view of static records and
  release-dependent derived data; consumers should not reach into
  `eve-argus`'s dynamic database to obtain derived market groups.

Illustrative provider-based usage (names and integration are provisional):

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

### Current static database ownership

The embedded `eve-link` owns a dedicated `eve-sd` database for Argus. A
parent-managed flag for separate market apps and an upstream `eve-sd` managed
mode are not requirements.

The current Argus snapshot combines `eve-sd` records with release-pinned
derived market-group data under a lifecycle lock. Direct mutations through the
mounted `util eve-sd db` commands bypass that coordination. Keep using the
Argus static lifecycle operations for coordinated updates; the dedicated
database does not itself enforce this.

### Proposed `eve-sd` issue

**Status:** Superseded historical proposal; not filed. The dedicated embedded
database and the decision to keep market functionality in Argus remove the
original sharing premise, so managed mode and the checklist below are not
current requirements. Keep this section as a record;
revisit it only if a concrete future integration establishes a need. Direct
embedded CLI mutations bypassing Argus coordination remain a separate issue,
not evidence that this proposed upstream solution is necessary.

The following is the prior draft, retained for context rather than as an
active specification:

**Current baseline:** The inspected `eve-sd` 0.6.2 source has
settings-driven `open_sde_database()` and `init_sde_database()` factories,
and a public path-based `SdeDatabase` with mutation methods. Its settings do
not have a managed-mode field. Do not confuse an application-managed database
location in current documentation with the proposed parent-managed read-only
mode. Verify released/installed behavior before filing or implementation.
It also generates release-identified models and converters, and can exercise
them against stored records; audit any additional integration requirements
before adding them to the proposed issue.

**Proposed title:** Add managed mode for shared static databases

**Problem:** `eve-argus` is expected to own updates to a static database shared
by its market-history and market-orders apps. Those apps still need read access
to static records, but must not independently initialize or change the shared
database. Hiding update commands in the market apps alone would not prevent
mutation through the mounted `eve-sd` CLI or its public Python APIs.
The current Argus `util eve-sd db` mount exposes sync, rollback, and retention
directly; these do not acquire Argus's lifecycle lock or rebuild its derived
cache. Managed consumers must not gain these paths through mounted commands.

**Proposed scope:**

- Add an explicit `managed_mode` setting to `EveSDSettings`. A managed
  consumer receives an explicitly configured database location and can open
  read-only, release-pinned snapshots; it must not create a missing database
  or silently choose an app-local fallback.
- In managed mode, reject static-data lifecycle mutations through the
  managed consumer API and CLI, including initialization, creation,
  synchronization, reset/replacement, rollback, and pruning retained
  releases. Return a clear, repository-standard error identifying the
  restriction. Audit direct `SdeDatabase` methods and explicit CLI database
  path overrides: decide how managed settings reach these entry points or
  expose a separate read-only facade and ensure the embedded consumer uses
  it. Do not claim a settings-only guard controls direct construction without
  changing those APIs.
- Keep read operations available in managed mode, including access to the
  active release identity. Provide a documented snapshot/context API whose
  lifetime and consistency rules allow readers to coexist safely with the
  managing app's update lifecycle.
- Keep update authority explicit. The parent `eve-argus` integration uses a
  managing configuration/API for update operations; a managed consumer must
  not be able to disable its own guard implicitly. Document that application
  mode is not an OS-level security boundary; independently constructed
  unmanaged clients and filesystem access remain outside its protection.
- Add focused tests for permitted reads, rejected mutations through both API
  and CLI entry points, missing/invalid configured paths, and snapshot/update
  coordination. Document the setting and behavior.

**Out of scope:** Moving Argus-specific derived market-group data into
`eve-sd`, choosing whether the ESI cache is shared, or implementing the
market-app APIs themselves. `eve-argus` remains responsible for adapting
Argus-derived data to the static snapshot and for deciding how its owner
coordinates updates.

**Historical checklist (not active work):**

- [ ] Confirm the `EveSDSettings.managed_mode` name and configuration shape
      with the `eve-sd` maintainers.
- [ ] Confirm all public mutation entry points and the read-only snapshot
      contract to include in the issue.
- [ ] Confirm how `eve-link` propagates a managed `eve-sd` configuration to
      embedded APIs and CLI commands without changing the parent's own update
      authority.
- [ ] Record any verified gaps in schema/model generation, incremental update,
      or static-store querying needed by Argus; avoid requesting features
      `eve-sd` already provides.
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

## Decisions to resolve or revisit

The migration and ownership decisions recorded above are settled. The
following original questions remain context for future work; do not redo
completed migrations or treat resolved decisions as blockers.

- Which initial operations are required by both the CLI and the server?
- Which data loads are expensive enough to merit reuse, and what invalidates
  them?
- Should progress be an application event/callback contract or only a CLI
  concern?
- Which companion-package APIs are missing, and who owns each change?
- How should Argus migrate its former `eve-link` integration to the new public
  API and nested settings while preserving existing fetch behavior?
- Which edge-case semantics should apply to empty or bare dotenv values in
  the family settings target?
- Which static datasets and generated models must Argus consume, and how are
  generated artifacts kept compatible with releases?
- Is the `eve-sd` store sufficient, or do measured workloads justify an
  Argus-owned derived cache or additional static-data store?
- Which market read and summary operations should Argus expose to future
  adapters, and what are their typed request/result contracts?
- Where should the coherent static snapshot and release-dependent derived
  data API live?
- How should direct embedded `eve-sd` mutations be coordinated with Argus's
  release-dependent cache?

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
- Settings use the family loading and initialization pattern, reuse the
  applicable maintained snippets, and initialize the new configuration without
  legacy compatibility layers.
- API tests cover successful results and representative validation/failure
  cases; CLI tests cover option-to-operation translation and presentation.
- Static imports and updates use the chosen `eve-sd` APIs; generated models,
  release compatibility, and any retained derived-data cache have documented,
  tested update and recovery workflows.
- Invalid static records fail with guidance to update to the latest SDE
  release, including after rollback to an incompatible older schema.
- No command that needs a reusable companion capability depends on another
  package's CLI internals or on an undocumented `eve-argus` directory layout.
- Market-history and market-order functionality remains within Argus, with
  documented ownership and resource lifetimes.
- Each major capability has a discoverable, typed entry surface documenting its
  inputs, outcomes, failures and resource ownership. Tests or maintained
  documentation show one representative caller path.
- Protocols are limited to genuine collaboration boundaries and are not used
  merely to wrap one implementation. Internal module dependencies do not bypass
  the declared entry surface.
- The resulting package boundaries support a future server adapter without
  requiring a second implementation of application logic.
