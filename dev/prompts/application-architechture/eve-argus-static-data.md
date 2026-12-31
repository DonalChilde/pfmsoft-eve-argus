# Eve Argus static-data package

## Status

**Native package and breaking static cutover complete and validated.**

This child plan refines the static-data boundary in the
[parent architecture plan](./application-architecture.md).

Completed:

- Direct manifest-linked imports for all ten supported datasets, schema checks,
  localization, immutable generations, and typed snapshots.
- Offline initialization, import, activation, recovery, validation, and pruning.
- Native static reads for all maintained report, export, and fetch consumers.
- Removal of legacy lifecycle commands, selectors, adapters, snapshots,
  derived-data cache ownership, and static-only dynamic-database coordination.

The latest integrated validation passed 1,625 maintained tests with 35 existing
deprecation warnings. See [breaking cutover implementation](#breaking-cutover-implementation)
for the completed validation and development-database verification record.

No legacy static caller migration remains in this plan. Remaining legacy
market-history readers and reports require a separate history migration, not
another static cutover.

Current CLI imports and schema checks require explicit `--download`; import
also requires `--offline`. Native Python `ReleaseSource` implementations remain
supported. Do not restore Eve-SD database source paths or compatibility APIs.

### Historical restart handoff: 2026-12-25

The handoff and progress entries below record earlier migration stages.
The completion status above and the breaking-cutover record supersede their
legacy defaults, pending tasks, and transitional interfaces. Verify current
source before new work; do not restart completed slices.

Recent completed steps include:

| Commit | Completed step |
| --- | --- |
| `75aca95` | Constrain source progress asset types |
| `4165332` | Expose release source protocol from legacy adapter |
| `2105e5c` | Share static source progress callback type |
| `fff8118` | Test neutral progress in legacy static operations |
| `fd2efda` | Normalize missing datasets in legacy source adapter |
| `5bd1517` | Unify static release progress callbacks |
| `514c15d` | Make legacy source progress events neutral |
| `5b83061` | Isolate legacy industry planner snapshot reads |
| `751e7ca` | Isolate deferred legacy blueprint decoding |
| `3330f19` | Isolate legacy scrapmetal material reads |
| `675e8e5` | Isolate legacy price-summary system reads |
| `0d0e24d` | Share legacy corporation report conversions |
| `03c6657` | Isolate legacy market-group export conversion |
| `f0ea9bd` | Isolate legacy market-order region reads |
| `812e48c` | Report unavailable downloaded datasets through the source contract |
| `8bcc72d` | Isolate legacy Eve-SD source error compatibility |
| `ee8b6cf` | Add a source-neutral missing-dataset contract |
| `c0ecdb8` | Protect downloaded schema cache from caller mutation |
| `49adb20` | Retry and report HTTP protocol failures during direct download |
| `81aad1e` | Keep opened snapshot provenance immutable |
| `f1e271e` | Keep downloaded-source identity immutable |
| `81bdd79` | Keep existing-source identity immutable |
| `da49087` | Verify default history selection cannot fall back to legacy storage |
| `0e3319b` | Switch application and CLI defaults to Argus static data |
| `266604a` | Verify conflicting source flags for all migrating commands |
| `5b87b52` | Share legacy region-name reads for reports |
| `fb7e081` | Share legacy type reads for reports |
| `7735f44` | Isolate the legacy history-selection adapter |
| `5aeb15c` | Add explicit legacy source selection to migrating commands |
| `4a679c6` | Retry interrupted gzip transfers |
| `b382d54` | Verify direct downloads feed native exports and history selection |
| `3f43f6d` | Reject incomplete HTTP downloads before publication |
| `8ce6c89` | Check remote schemas without downloading dataset records |
| `f776363` | Download the supported SDE subset directly from one manifest |
| `5ccc7fd` | Share owned-source import and cleanup handling |
| `334946c` | Preserve both import and temporary-source cleanup errors |
| `8192b31` | Verify downloaded-source upgrade recovery |
| `db28837` | Download and import through an isolated temporary source |
| `ea8abe3` | Clarify legacy and Argus lifecycle command help |
| `e3db928` | Use Argus records for history failure messages |
| `2adcee1` | Share history selection's blueprint and material candidate logic |
| `a482770` | Normalize legacy history-selection regions |
| `440ac52` | Normalize legacy history-selection types |
| `a06eb51` | Normalize legacy scrapmetal materials |
| `9c765b5` | Normalize legacy types in trade and scrapmetal reports |
| `8375087` | Normalize legacy types in summary and planetary reports |
| `3dc7348` | Normalize corporation types and industry activities |
| `8f8aa5f` | Use static paths for industry inputs |
| `46eca1b` | Use static paths for trade and scrapmetal reports |
| `c2288dd` | Use static paths for summary and planetary reports |
| `57e367a` | Add legacy path adapter and use it for corporation inputs |
| `959eaf3` | Verify native market-group import and queries need no legacy cache |
| `35562a3` | Distinguish JSON Booleans from numbers in schema comparison |
| `95e897d` | Correct batched market export validation and language overrides |
| `c7f5ec1` | Verify isolated Eve-SD source upgrades and schema rejection |
| `b2adea7` | Batch published market-group memberships for exports |
| `ffef7b6` | Record failed imports for numeric overflow |
| `6acdfa2` | Correct interrupted import report source type |
| `52a47b9` | Explicit offline Argus catalog initialization |
| `6925d98` | Opt-in active-generation schema preflight |
| `48674b6` | Compare imports with active retained schemas |
| `15b4c35` | Reserve `Record` for top-level dataset models |
| `adb9d6d` | Opt-in scrapmetal reports |
| `2e714fa` | Complete blueprint dataset, release format 6 |
| `2ab883a` | Opt-in market-history selection |
| `4397972` | Opt-in industry reports |
| `67447cc` | Correct format-6 model-version metadata |
| `7de6e04` | Explicit offline import recovery |
| `95211fe` | Read-only retained-generation validation |
| `0f95575` | Explicit offline inactive-generation pruning |

Atomic publication and persistent failure reports were completed earlier in
`af83d5b`. Do not replace that implementation with the earlier importer draft.
Historical progress entries below describe behavior at the time of each step;
the current decisions in this handoff supersede them.

#### Breaking-refactor decision

Complete this migration as a breaking change. Eve-Argus callers must use the
native static package and its Eve-Argus models; preserving old Eve-SD APIs,
commands, options or behavior is not a goal. Do not add shims, wrappers,
compatibility branches or adapters to keep legacy code working. Remove the
transitional legacy paths and update or delete their callers directly. Keep
source abstractions only when they serve the native static package contract,
not to bridge Eve-SD code. Update tests and user-facing documentation to the
new contract, and call out the breaking change.

#### Breaking cutover implementation

The native static cutover is implemented. All maintained report, export and
fetch consumers use Argus snapshots and records. Transitional static selectors
and Python `argus_static` parameters are removed. Native lifecycle commands
remain; legacy `create`, `sync`, `releases`, `rollback`, `reset` and the direct
`util eve-sd` command are removed.

The Eve-SD source adapter, generated-model adapters, legacy snapshot, derived
market-group cache and their static-only dynamic-database coordination are
removed. Import and preflight use `SourceDatasetNotFoundError`, not Eve-SD
exception compatibility. Native market paths accept `TypeRecord` and
`MarketGroupPath` only.

Both `static import` and `static check-schema` require explicit `--download`.
Their obsolete database `--from` and retained-source `--release` options are
removed. Custom native `ReleaseSource` implementations remain supported by the
Python API. Import still requires `--offline` and reports publication and
cleanup failures together.

Eve Link continues to own its settings tree, including
`eve_sd_settings.default_tenant`; this vendor configuration does not open an
Argus legacy static database. Removing transitive Eve Link packages or changing
its configuration contract is outside this cutover.

The configured development application's active native release
`20261217T111834Z`, generation `00f0f7ea85d7406e82504638a14b2fef`, passed read-only
validation for format 6 and all ten datasets. Its configured legacy static file
and exact SQLite sidecars were already absent, so no database was deleted.
Dynamic data and both market-history database paths were left untouched.
Legacy market-history readers remain a separate migration.

Integrated validation passed: 1,625 maintained tests, with 35 existing
order-summary deprecation warnings. Changed Python files pass Ruff and format
checks; changed application source passes `ty`; `git diff --check` passes.
The active development generation was validated again after the full suite.
No live ESI requests or dependency installs were used.

Next, migrate remaining legacy market-history readers independently. The
sections below record the previous transitional state and are historical, not
instructions to restore compatibility.

#### Historical migration state

The types-export, map-dataset, price-summary, history-summary, planetary
operations, market-order file-selection, hub-trades, station-trades,
corporation-blueprint, corporation-jobs and scrapmetal slices are complete.
Format-6 imports include industry activities, type materials and blueprints.
Market-history selection and industry reports use Argus by default. Report,
export and fetch commands and their Python application functions use the active
Argus generation by default. `static init --offline` initializes the Argus
catalog. The `--argus-static` and `--legacy-static` switches and Python
`argus_static=False` selection are transitional migration interfaces, not
supported compatibility contracts; remove them during the breaking cutover.
Missing Argus storage never triggers a fallback.

The source protocol and `SourceDatasetNotFoundError` now live in
`static.release_source`. Existing imports of `ReleaseSource` from the importer
are transitional and may break. Import and preflight currently accept both the
neutral error and the legacy Eve-SD missing-dataset error. Remove the legacy
exception compatibility module and Eve-SD-specific error handling as part of
the cutover. Import failures and cleanup failures must remain visible together.

The downloaded source reports datasets outside its supported subset as
unavailable through the neutral contract. Default Python schema preflight can
therefore compare all supported schemas without downloading changelog records.
The CLI's remote preflight still explicitly skips changelog checks.

Region selection, market-group export, corporation reports, price summaries,
scrapmetal and industry planning currently isolate generated-model reads and
conversions in legacy adapters. These are transitional code and must be removed
with their legacy paths, not expanded or treated as a supported extension
point. Preserve required report behavior using native Eve-Argus records.

Static source APIs report progress using the public `SourceProgress` event,
with the same dataset, asset type and completed/total fields for manifest
downloads and supported release sources. `SourceProgressCallback` is defined
once in the source contract, with asset types restricted to `schema` and
`jsonl`. Remove progress translation for the legacy SDK along with its source
adapter. Keep native source errors explicit; do not accept Eve-SD exceptions
for compatibility.

#### Historical cutover checklist

The implemented cutover follows this checklist. Keep changes narrow and tested.
Treat the cutover as breaking: update maintained callers to native APIs and
delete legacy code instead of preserving it through adapters.

1. **Remove obsolete legacy lifecycle CLI code.**
   `static init --legacy-static`, `create`, `sync`, `releases`, `rollback` and
   `reset` can still manage the Eve-SD database and derived market-group cache
   through transitional code. Remove these command paths and their options.
   Keep `static init` for the Argus catalog; do not move old commands into a
   compatibility group or redirect them to Argus storage.
2. **Move remaining workflows to native snapshot reads.** Corporation jobs,
   corporation blueprints, industry planning, scrapmetal, station trades, hub
   trades, price summaries, planetary operations and history summaries still
   have direct legacy snapshot branches. Replace those branches with native
   Eve-Argus snapshot operations and records, then remove the legacy branches.
   Preserve required report behavior, validation and error details. Keep native
   snapshot resources open for the full operation when callbacks or report
   collection depend on that lifetime.
3. **Remove generated-model helpers and legacy export adapters.**
   `static.helpers`, `helpers.type_materials`, `cli.export._legacy_types` and
   `cli.export._market_group_data` still use generated Eve-SD models or private
   legacy static modules. Replace maintained functionality with direct
   Eve-Argus record use; delete obsolete helpers and adapters, including their
   tests, rather than retaining bridges for old callers.
4. **Remove Eve-SD error compatibility.** Several report, export and fetch
   commands still catch Eve-SD `SdeError` for legacy paths. Replace these with
   native expected-error handling, preserving useful specificity and nonzero
   failure status. Delete legacy exception translators and compatibility
   branches; do not catch unexpected exceptions as success.
5. **Delete superseded legacy ownership.** Once callers are native, remove the
   old `static.snapshot` path, `derived_market_groups`, `market_group_cache`,
   Eve-SD source adapter, legacy history membership checks and dynamic-database
   lock coordination used only by static data. Retain only resources required
   by the Argus static database lifecycle.
6. **Validate the breaking cutover.** Verify native behavior and no-fallback
   behavior for every maintained caller; exercise direct manifest imports and
   supported native `ReleaseSource` implementations; verify offline restart,
   rollback, reports, recovery and pruning. Confirm removed legacy commands,
   options, imports and source paths are absent. Run focused caller tests, the
   maintained test suite, Ruff, formatting, `ty` and `git diff --check`.

Static import, validation and snapshot path reads now share market-path logic
without loading the legacy generated-model adapter. The temporary Argus
report-path adapter has been removed. The legacy snapshot and its shared-path
re-export remain transitional code to remove, not compatibility contracts.
Snapshots provide a batch `market_group_paths()` query for all or selected
groups.
History and price summary, station and hub trade, corporation blueprint and
jobs, and scrapmetal collectors no longer import generated Eve-SD models.
Their applications convert legacy types and scrapmetal materials to Argus
records, but legacy-record acceptance through structural protocols is
transitional and must be removed.
The history-summary, price-summary, planetary-operations, station-trades,
hub-trades, scrapmetal, corporation-blueprints, corporation-jobs,
market-history-selection and industry applications still load legacy adapters
when obsolete legacy paths are selected. Remove those paths and adapters.
History summaries, price summaries, planetary operations, corporation jobs,
corporation blueprints, station trades, hub trades, scrapmetal, industry inputs
and market-history selection pass native market paths directly on the Argus
path. These native workflows are the target contract. Remove legacy input
normalization, cached group-membership validation and
`_legacy_history_selection.py`; retain only validation required for native
records. Remove the shared legacy type and region-name readers.

The maintained suite passed 1,705 tests after the source-boundary changes.
It excludes
`tests/test_market_order_summary_performance_proof.py`, whose historical proof
module is absent. Project-wide Ruff reports 28 existing issues in unrelated
files; project-wide format check reports an existing Python example in this
plan. Changed source files pass Ruff, format and `ty` checks. Two existing
test files have unrelated `ty` diagnostics: a context-manager return in
`test_cli_static_database.py` and optional mock call arguments in
`test_market_history_selection_static.py`; checking all modified tests also
reports existing diagnostics in the hub-trades, station-trades and corporation
jobs test modules. Native type and market-group exports
and market-order selection run through the full CLI without loading legacy
adapters. The remaining legacy lifecycle operations and their derived-data and
dynamic-database coordination are obsolete and scheduled for deletion.

Maintained callers import native record models from the public static package.
Temporary market-path compatibility helpers and legacy branches still use
private modules; remove them rather than maintaining compatibility. Native
exports resolve localized market paths and direct published-type memberships
in batches; preserve the required output formats. The existing integration
test imports three local Eve-SD releases through a separate source database;
replace or remove this obsolete Eve-SD database test in favor of direct
manifest-linked SDE file coverage.
`static import --download --offline` fetches one manifest for the configured
tenant, then checks the ten supported schemas before downloading any JSONL
datasets. It downloads only those datasets and streams their records into
Argus; it does not create an Eve-SD database. It removes its temporary files
after normal completion or handled failure. A hard interruption may leave
temporary files. Manifest acquisition failures precede import reports; later
download and conversion failures are recorded. Cleanup failures after
publication identify the activated generation. If import and cleanup both
fail, the CLI reports both errors. The direct path was also checked against
the official release: 54,147 types and 2,127 market groups imported.
`static check-schema --download` checks the latest manifest and ten schemas
without downloading records or reading the schema changelog. It supports
`--against-active`; `--from` and `--release` cannot be combined with it.
The current legacy existing-source preflight and import paths still use Eve-SD
databases; remove them during the breaking cutover. Eve-Argus actively obtains
SDE content through direct manifest-linked downloads, not through Eve-SD.
HTTP responses shorter than their declared content length are retried and
cannot publish a partial generation. Truncated gzip streams are also retried,
with the current generation retained after repeated failures. Malformed HTTP
responses are retried and recorded as failed imports if they persist; invalid
URLs fail without retry. Native sources expose immutable release identities,
and downloaded schema reads return independent copies. Opened Argus snapshots
also expose immutable generation provenance. An integration test imports a
mocked direct download and uses it for both exports and history selection
without creating legacy or dynamic databases. The README documents the direct
download workflow.

Market-group paths belong in the Argus static release: derive them during
import and query the stored data. Published memberships come from the types
table. Do not introduce a separate derived-data cache for the Argus path.
The existing cache serves only the obsolete legacy workflow; remove it and its
dynamic-database coordination as part of the breaking cutover. Native imports
and reads are tested with the legacy cache module unavailable.

When an app update changes a supported schema, download and import a compatible
SDE release through its manifest. The packaged baseline determines import
compatibility; an older active schema does not block the new import. Keep prior
generations. Automatic downgrade, versioned directories and cross-version data
migration are deferred. If an SDE release has an unsupported schema, reject
its import and keep the current supported generation usable until Eve Argus
supports that schema.

Inspect each remaining caller before choosing its dataset scope. Remove the old
snapshot and its dynamic-resource coordination as callers move to the native
static package; do not preserve them as a compatibility path.

#### Read these implementation boundaries

- [`static/__init__.py`](../../../src/pfmsoft/eve_argus/static/__init__.py):
  public Argus records, reports, metadata, lifecycle and snapshot operations.
- [`static/importer.py`](../../../src/pfmsoft/eve_argus/static/importer.py),
  [`static/database.py`](../../../src/pfmsoft/eve_argus/static/database.py) and
  [`static/catalog.py`](../../../src/pfmsoft/eve_argus/static/catalog.py):
  conversion, release storage, atomic publication and persisted reports.
- [`static/models.py`](../../../src/pfmsoft/eve_argus/static/models.py),
  [`static/metadata.py`](../../../src/pfmsoft/eve_argus/static/metadata.py) and
  [`static/read_snapshot.py`](../../../src/pfmsoft/eve_argus/static/read_snapshot.py):
  complete records, supported schemas and SQL-backed reads.
- [`static/release_source.py`](../../../src/pfmsoft/eve_argus/static/release_source.py),
  [`static/download.py`](../../../src/pfmsoft/eve_argus/static/download.py), and
  [`static/preflight.py`](../../../src/pfmsoft/eve_argus/static/preflight.py):
  native source contracts, pinned manifest downloads, and advisory schema checks.
- [`cli/export/types.py`](../../../src/pfmsoft/eve_argus/cli/export/types.py) and
  [`cli/export/market_groups.py`](../../../src/pfmsoft/eve_argus/cli/export/market_groups.py):
  completed opt-in export migration patterns.
- [`static tests`](../../../tests/pfmsoft/eve_argus/static),
  [`static CLI tests`](../../../tests/pfmsoft/eve_argus/test_cli_argus_static.py)
  and [`types export tests`](../../../tests/pfmsoft/eve_argus/test_cli_export_types.py):
  maintained contracts and isolated fixtures.

#### Preserve these decisions

- Import, activation and database switching happen offline through explicit
  user commands. Applications restart afterwards. No automatic trigger is
  required.
- Static storage uses `static/catalog.sqlite`, `static/releases/` and
  `static/staging/` below the application directory. Do not use real local
  application databases for development tests.
- Completed release files are immutable. Registration, activation and report
  completion share one catalog transaction; started reports commit separately.
  Publication uses a no-replace hard link on the same filesystem so a
  generation-ID collision cannot overwrite an existing file.
- Failed attempts retain diagnostics. Explicit offline recovery marks
  interrupted reports as failed and lists staged and unregistered entries.
  Recovery preserves those files. Offline pruning removes one explicitly named
  inactive generation and retains its import diagnostics and retired ID.
- Activation and rollback run retained-generation validation before switching.
  An invalid generation leaves the current selection unchanged.
- Snapshot opening checks release identity and model version against the
  selected catalog entry before exposing any records.
- The configured SDE tenant controls import, activation and read tenant checks.
  Another tenant requires matching configuration.
- All eight supported languages are prepared during import. Query methods
  return localized strings without doing fallback work. Reports group fallback
  counts by dataset, language and outcome; import logs one concise summary.
  The import-report summary API and CLI option aggregate counts without loading
  individual diagnostics, which remain available in detailed reports.
- Corporation report name lookups pass the captured application language to
  ESI. Eve-Link includes the effective language header in its cache identity.
  Market-order fetch requests also use the configured language; their stored
  order records contain no localized names.
- Market-history selections capture the application language for subsequent
  discovery and history requests. Stored history has no localized names.
- Market-price, industry-index and corporation snapshot fetches pass the
  configured ESI language. Their stored records contain no localized names.
- Import relationship failures identify the affected table, rowid, parent table
  and foreign-key index. Missing or changed schemas report both candidate and
  supported releases and builds, with upgrade guidance.
- A snapshot validates derived market paths before its first path or descendant
  query. Missing required translations fail instead of shortening a path or
  silently removing records from a collection.
- The importer distinguishes absent optional source fields from invalid explicit
  null values in the supported non-nullable schemas.
- Top-level record fields outside the matched schema fail import instead of
  being silently discarded. Supported schemas with top-level fields absent
  from the converter also fail before staging, including empty datasets.
  This is not full JSON Schema validation.
- Numeric overflow during dataset conversion records a failed import and
  identifies the dataset rather than leaving the attempt in progress.
- Collection methods return dictionaries keyed by record ID. Publication
  filtering runs in SQL and preserves missing flags as `None`.
- Dataset-level static models use the `Record` suffix. Nested blueprint and
  type-material models use dataset-prefixed names without that suffix.
- Preflight is advisory. It checks official `afterBuildNumber` thresholds and
  falls back explicitly when history is insufficient. Import always checks its
  actual schemas again.
- Import checks candidate schemas against the packaged baseline without
  depending on the active generation's schemas. Record reads and activation
  reject retained schemas that differ from or are missing from the current
  baseline. Older formats remain available for validation and comparison.
- `static check-schema --against-active` also compares all source schemas with
  the active generation without importing. Its opt-in JSON output separates
  baseline and active results; either confirmed difference exits nonzero.
  An active-only difference is diagnostic, not an import blocker.
- `static init --argus-static --offline` initializes an empty Argus catalog
  without replacement. The existing `static init` remains the legacy default.
- The `--argus-static` migration flags are temporary. Legacy callers remain the
  default until migration is complete.

#### Validation and environment

Use the project-root `.venv`, Python `>=3.15`, and `uv run --no-sync`. Ask before
installing or synchronizing dependencies. `PROJECT-OVERVIEW.md` was absent in
this session; use the repository instructions, manifest and maintained source.
Keep temporary files in `dev/tmp`. Do not push.

The last maintained regression run passed **1,569 tests**:

```bash
uv run --no-sync pytest -q \
  --ignore=tests/test_market_order_summary_performance_proof.py \
  --disable-warnings
```

The excluded experimental file has 15 setup errors because
`market_order_summary_performance` is absent. This is a known unrelated
baseline failure, not a static-data regression. Proof scripts are historical
experiments, not maintained implementation guidance.

Start validation with the affected static and export tests. Use the full
command above after targeted tests pass. Run `uv run --no-sync ruff check`,
`uv run --no-sync ruff format --check` and `uv run --no-sync ty check` on the
changed files. Relevant changed files passed Ruff, `ty` and Pylance syntax checks.
Project-wide Ruff reports pre-existing issues in unrelated files. The
project-wide format check also reports an unchanged Python example in this plan.

The official baseline release `20261217T111834Z`, build `3857798`, was
converted in an in-memory SQLite database. All 81,414 records in the ten
supported datasets passed retained-schema, translation, derived-market-path,
foreign-key and integrity checks. All 5,164 blueprint records round-tripped
exactly. Some blueprint child type IDs are absent from the source types
dataset, so the import preserves those references without child type foreign
keys. None of the published manufacturing blueprints with a single product
referenced a missing product type in that baseline.
The original release schemas for formats 1-5 also passed in-memory validation
with representative records.

#### Previous session completion issue

The completion checker rejected the previous handoff despite terminal results
showing completed tests, commits and a clean worktree. A later read-only attempt
to inspect the session log was denied, so the exact earlier denied command was
not recovered. Do not treat the checker's stale claims as source changes or
repeat the denied log inspection. Verify current Git state and test results
directly when needed.

This handoff requests continued development, not another investigation of that
completion issue.

### Historical implementation progress

**2026-12-25: explicit generation pruning implemented.** The offline
`static prune --generation GENERATION_ID --offline` command and Python
`prune_generation()` remove exactly one inactive retained file. They reject
active generations, unsafe paths and symlinks. Import reports and their removed
generation IDs remain available. Existing format-1 catalogs upgrade to format 2
within the pruning transaction. If file removal fails after catalog update,
recovery lists the unregistered file; errors remain visible.

**2026-12-25: retained-generation validation implemented.** The CLI
`static validate --generation GENERATION_ID` and Python `validate_generation()`
check the catalog identity, SQLite integrity and relationships, model and
derivation versions, retained schema hashes, complete translations and
derived market paths. Validation is read-only and does not authenticate source
data or change the active generation. Retained format-5 generations remain
supported.

**2026-12-25: interrupted-import recovery implemented.** The offline
`static recover --offline` command and `recover_imports()` mark unfinished
attempts as failed, list staging and unregistered release entries, and preserve
the active generation and all files. Recovery never registers orphan files,
initializes a missing catalog, or runs automatically. Inspect listed files
before deciding how to handle them; retention and pruning remain pending.

**2026-12-25: industry reports migrated behind an opt-in flag.** The CLI
`reports industry --argus-static` and Python
`collect_industry_report(..., argus_static=True)` read types, groups, categories,
systems, market paths and blueprints from one Argus generation. Selection modes,
manufacturing, copying, invention and reactions retain legacy calculations.
English source names still determine science skills and rig classification;
display names use the configured language. The Argus path avoids the legacy
lifecycle lock and never falls back to Eve-SD. Formats 1 through 5 require a
new import for blueprints.

**2026-12-25: market-history selection migrated behind an opt-in flag.** The
CLI `fetch market-history --argus-static` and Python
`prepare_history_selection(..., argus_static=True)` support explicit,
validated, active, market, industry and scrapmetal modes. Selection is pinned to
one Argus generation and closes its snapshot before discovery or fetching.
Group filters include parent and empty groups. Industry selection includes
blueprints, materials and products but not skills; scrapmetal selection uses
fixed materials only. The legacy path remains the default. Missing Argus data
is an error, not a fallback. Validation: 202 focused tests passed.

**2026-12-25: blueprint dataset implemented.** Format-6 generations store the
complete blueprint record, all six activity kinds, ordered materials, products,
skills, optional probabilities, and absent versus empty collections. Official
material and product IDs may refer to types absent from the same source release;
the importer preserves those IDs rather than rejecting them. The baseline schema
matches, and all 5,164 official blueprint records round-tripped in memory.
Formats 1 through 5 remain readable and require a new import for blueprint
queries. Validation: 1,429 maintained regression tests passed.

**2026-12-25: scrapmetal reports migrated behind an opt-in flag.** The CLI
`reports scrapmetal --argus-static` and Python
`collect_scrapmetal_reports(..., argus_static=True)` use localized Argus types,
fixed type materials and market paths from one generation. Randomized
materials remain excluded from calculations. History is still optional. The
legacy path remains the default; the Argus path does not fall back or take
the legacy lifecycle write lock. Formats 1 through 4 need a new import.

**2026-12-25: type materials dataset implemented.** Format-5 generations store
ordered fixed and randomized materials, including the distinction between an
absent and an empty randomized list. Parent and material IDs reference stored
types. Formats 1 through 4 remain readable and unchanged; material queries on
those generations require a new import.
The packaged schema matches the official baseline. All 9,669 official records
round-tripped in memory with valid type references. Validation: 417 focused
tests and 1,418 maintained regression tests passed. Changed Python files passed
lint and format checks; the static package and changed static tests passed `ty`
and Pylance syntax checks.

**2026-12-25: corporation jobs migrated behind an opt-in flag.** The CLI
`reports corporation-jobs --argus-static` and Python
`prepare_corporation_jobs(..., argus_static=True)` use localized Argus types,
market-group paths and unlocalized industry activities from one generation.
ESI name resolution remains unchanged. The legacy path is still the default;
the Argus path does not fall back or take the legacy lifecycle write lock.
Format-1 through format-3 generations need a new import for this report.
Validation: 151 focused tests and 1,411 maintained regression tests passed.
Changed files passed lint, format, type and Pylance syntax checks.

**2026-12-25: industry activity dataset implemented.** Format-4 generations
store each official activity ID, unlocalized name and description. The public
snapshot returns ID-keyed records. Formats 1 through 3 remain readable and
unchanged; activity queries on those generations require a new import.
The packaged schema matches the official baseline. All six official activity
records imported successfully in memory. Validation: 355 focused tests and
1,409 maintained regression tests passed. Changed Python files passed lint and
format checks; the static package and changed static tests passed `ty` and
Pylance syntax checks.

**2026-12-25: corporation blueprints migrated behind an opt-in flag.** The CLI
`reports corporation-blueprints --argus-static` and Python
`prepare_corporation_blueprints(..., argus_static=True)` use localized Argus
types and all market-group paths, including the blueprint root. Inventory and
missing-original calculations retain their existing behavior. ESI name
resolution remains unchanged. The legacy path is still the default; the Argus
path does not fall back or take the legacy lifecycle write lock.
Validation: 110 focused tests and 1,404 maintained regression tests passed.
Changed files passed lint, format, type and Pylance syntax checks.

**2026-12-25: station trades migrated behind an opt-in flag.** The CLI
`reports station-trades --argus-static` and Python
`collect_station_trade_reports(..., argus_static=True)` use localized Argus
types and full market-group paths. History remains optional. The legacy path
remains the default. The Argus path does not hold the legacy lifecycle write
lock or fall back to Eve-SD.
Validation: 138 focused tests and 1,402 maintained regression tests passed.
Changed files passed lint, format and Pylance syntax checks; production files
passed `ty`. The station-trades test file retains two pre-existing `ty` errors
in its invalid-options parameterization.

**2026-12-25: hub trades migrated behind an opt-in flag.** The CLI
`reports hub-trades --argus-static` and Python
`collect_hub_trade_reports(..., argus_static=True)` use localized Argus type
records and full market-group paths. Parent and empty groups remain valid
filters. The legacy path remains the default. The Argus path does not hold the
legacy lifecycle write lock or fall back to Eve-SD.
Validation: 135 focused tests and 1,399 maintained regression tests passed.
Changed files passed lint, format and Pylance syntax checks; production files
passed `ty`. The hub-trades test file retains two pre-existing `ty` errors in
its invalid-options parameterization.

**2026-12-25: market-order file selection migrated behind an opt-in flag.**
`fetch market-orders --from ... --argus-static` validates file-region IDs
against the active Argus generation before starting fetch resources. Missing
Argus map data is an error; it never falls back to Eve-SD. Explicit IDs and
hub selection retain their existing behavior.
Validation: 50 focused tests and 1,397 maintained regression tests passed.
Changed files passed lint, format, type and Pylance syntax checks.

**2026-12-25: planetary operations migrated behind an opt-in flag.** The CLI
`reports planetary-operations --argus-static` and Python
`collect_planetary_operations(..., argus_static=True)` use a single Argus
generation for both price scopes and the history report. The legacy path
remains the default. Missing Argus storage is an error, not a fallback.
Validation: 39 focused tests and 1,393 maintained regression tests passed.
Changed files passed lint, format, type and Pylance syntax checks.

**2026-12-25: history summaries migrated behind an opt-in flag.** The CLI
`reports history-summary --argus-static` and Python
`collect_history_summaries(..., argus_static=True)` use localized Argus records
and stored market paths. They do not open the legacy static snapshot or take
its dynamic lifecycle lock. Legacy behavior remains the default. The price and
history paths share their Argus market-path adapter.
Validation: 54 focused tests and 1,391 maintained regression tests passed.
Changed files passed lint, format, type and Pylance syntax checks.

**2026-12-25: price summaries migrated behind an opt-in flag.** The CLI
`reports price-summaries --argus-static` and Python
`collect_regional_price_summaries(..., argus_static=True)` read localized types,
regions, systems and market paths from the active Argus generation. They never
open the legacy static snapshot or take its dynamic lifecycle write lock.
Existing callers keep the legacy default. Scope validation, prepared callbacks,
price calculations and output fields retain their existing behavior.
Validation: 39 focused tests and 1,388 maintained regression tests passed.
Changed files passed lint, format, type and Pylance syntax checks.

**2026-12-25: region and solar-system datasets implemented.** New format-3
generations contain complete localized map records, ordered ID lists, map
positions and stored region relationships. Format-1 and format-2 generations
remain readable and selectable for their original queries; map queries report
that a new import is required.

Both packaged schemas match the official baseline. An in-memory import of all
official baseline records passed its relationship check: 114 regions and 8,490
solar systems, alongside all five previously supported datasets. No real local
application database was used. Focused tests cover complete records, malformed
data, old-generation selection and unchanged retained files. Validation: 127
focused tests and 1,384 maintained regression tests passed. Changed Python
files passed lint, format, type and Pylance syntax checks.

**2026-12-25: types export migrated behind an opt-in flag.** `export types
--argus-static` reads only the active Argus generation. It preserves the CSV
columns, release filename, publication filter, overwrite protection and quiet
behavior. `--language` selects prepared translations; without it, the captured
application language applies. The legacy path remains the default. Missing
storage or format-1 datasets fail without falling back to Eve-SD.
Validation: 110 focused tests and 1,379 maintained regression tests passed.
Changed files passed lint, format, type and Pylance syntax checks.

The next slice is the price-report migration. First inspect its maintained
callers and add the complete `mapRegions` and `mapSolarSystems` datasets.

**2026-12-25: type relationship datasets implemented.** Imports now include
complete groups, categories and meta groups. The importer prepares translations
and checks their stored relationships. Public ID-keyed reads expose the source
fields, including optional flags and meta-group colors. New releases use format
2. Format-1 releases remain selectable and readable for their original queries;
new dataset queries report that another import is required.

The three packaged schemas match the official baseline. The official baseline
records have no missing group, category or meta-group targets. Validation:
117 focused static and export tests passed, including retained-generation
selection and unchanged release bytes. The maintained regression suite passed
1,374 tests, excluding the known experimental proof. The next step is the
opt-in types export migration; legacy export remains the default.

**2026-12-25: release-format compatibility prepared.** The database opener
accepts release formats 1 and 2, while the catalog remains at format 1.
Existing version-1 releases remain selectable and readable. The next slice must
create version-2 releases with the additional datasets and report explicitly
when those datasets are requested from version-1 releases. It must not modify
retained release files.

Compatibility validation: 29 focused foundation, import and snapshot tests
passed. Changed Python files passed lint, format and type checks.

**2026-12-25: foundations implemented.** The first slice now has Argus record
models, application language configuration, side-effect-free static paths,
typed release/catalog SQL, packaged official baseline schemas, structural
schema comparison and import-time translation preparation.

The existing Eve-SD-backed snapshot and CLI remain in place. The new database
foundation does not change their storage or automatically import local data.

Foundation validation: 11 focused/static-bootstrap tests passed. Targeted
lint and type checks passed, and packaged schemas match the local official
release `20261217T111834Z`, build `3857798`.

**2026-12-25: independent read APIs implemented.** `read_snapshot.py` now
provides `open_static_snapshot()` and complete localized type/market-group
queries. Collection results are keyed dictionaries. Publication filters execute
in SQL, and missing optional publication flags remain `None`. Market paths
return `(ancestor_ids, ancestor_names)` as ordered tuples, or `None` when the
type has no market group.

`source.py` provides an owned source context. It pins schema and raw-record
reads to one official release and fetches records in pages of 500. It does not
download data or modify the source release pointer.

Read-API validation: 18 focused/static-bootstrap tests passed. Targeted lint,
format, type and Pylance syntax checks passed.
The maintained regression run passed 1,318 tests after excluding the
uncommitted importer tests and the experimental performance-proof test file.
The latter has 15 setup errors because its proof module is absent.

**2026-12-25: offline import publication implemented.** Following authorization,
release registration, the active pointer and completed reports now commit in
one catalog transaction. Started attempts are stored separately. Expected
source, conversion, database and file failures retain failed reports without
changing the previous active release.

Fault-injection tests cover release registration, activation, report status,
fallback rows and file publication. They verify unchanged activation, rolled
back registration, retained row counts and complete fallback diagnostics.
Source-read failures and duplicate source IDs also preserve their diagnostics.
Overlapping offline maintenance is rejected without starting another attempt.

Publication validation: all 1,333 maintained tests passed, excluding only the
experimental performance-proof file whose module is absent. Changed importer,
catalog and test files passed lint, format and type checks. Importer and catalog
files also passed Pylance syntax checks.

Files can remain in staging, or as unregistered immutable releases, after a
failure. Process interruption can leave an in-progress report. Do not infer
automatic recovery, pruning or cleanup from the publication guarantees.

**2026-12-25: explicit offline CLI implemented.** `static import` imports an
existing Eve-SD source database into Argus storage. `static activate` selects a
retained generation, including an explicit rollback target. Both require
`--offline` confirmation and tell the operator to restart applications.

`static generations`, `state` and `import-reports` inspect catalog state without
initializing missing storage. `static supported` exposes packaged release/build
metadata without a database. These commands preserve the old static lifecycle
commands until caller migration is complete. At this stage, the import command
did not download or sync a source; the later `--download` option supersedes
that limitation.

CLI validation: 72 targeted tests passed, including the new commands, old
static CLI, bootstrap and importer tests. Targeted lint and type checks passed.

**2026-12-25: first caller migration implemented.** Market-group export now
offers `--argus-static` and an optional `--language` override. It reads only the
active Argus generation, keeps existing JSON/CSV shapes and never falls back
to Eve-SD. Legacy export remains the default during this bounded migration.
Remove the migration flag when the remaining callers have migrated.

The snapshot now exposes `market_group_path()` and
`market_group_type_ids(descendants=False)`. Both use stored relationships.
Published memberships can include descendants without loading type records.
Type-path lookup delegates to the group-path query.

**2026-12-25: independent schema preflight implemented.** `static check-schema`
reads a pinned existing Eve-SD source. It scans `_schemaChangelog` first, selects
supported table changes, and compares only affected schemas when history covers
the build range. Renamed tables still trigger comparison of the supported name.
Missing, malformed or truncated history and older candidates explicitly fall
back to comparing all supported schemas.

The typed report distinguishes recorded changes from confirmed differences,
lists actual compared datasets, records coverage/reasons, and recommends the
next action. No relevant entries are reported as "no schema changes recorded".
Confirmed incompatibility exits nonzero. Source-integrity errors propagate.
No dataset import or Argus publication occurs; import rechecks its actual
source regardless of a previous advisory result.

Official metadata uses `afterBuildNumber`: a change applies after that
threshold. Preflight selects thresholds at or above the supported build and
strictly below the candidate build. See the
[official SDE documentation](https://developers.eveonline.com/docs/services/static-data/)
and the
[official changelog schema](https://sde.evetech.net/tranquility/20261217T111834Z/_schemaChangelog.schema.json).
The source adapter owns a complete retained changelog read; truncated coverage
before the supported build does not authorize the shortcut.

**2026-12-25: tenant mismatch guards implemented.** Import, retained-generation
activation and snapshot opening compare the source/catalog tenant with the
embedded Eve-SD `default_tenant`. Wrong-tenant imports fail before staging and
retain reports; failed activation preserves the previous active generation.
Activation also verifies that release-file tenant metadata matches the catalog.
Configured nondefault tenants remain supported.

Validation: 159 targeted tests passed across static storage, preflight, new and
old CLI commands, both export paths and bootstrap. Targeted lint and type checks
passed.

**2026-12-25: public package entry surface implemented.** Python consumers can
import Argus records, reports, support metadata, lifecycle operations and the
snapshot context from `pfmsoft.eve_argus.static`. New static commands and the
Argus market-group export use this surface. Existing module imports and the
legacy snapshot remain available.

Final session validation: 1,367 maintained tests passed, excluding only the
known experimental performance-proof file whose module is absent. All 27
static/CLI/export source and test files checked passed lint and format checks.
Static modules and both changed CLI modules passed type checks. Pylance syntax
checks passed for the package entry surface, preflight, tenant helper and both
changed CLI modules.

Next: import the additional datasets required by the remaining callers, then
migrate those callers through the public package surface. Types export needs
groups, categories and meta groups; price reports need regions and solar
systems. Remaining lifecycle operations, retention, recovery and removal of
the old snapshot remain pending. Keep the market-group migration flag until
the caller migration is complete.

This prompt defines the first implementation slice from the architecture work
in
[`application-architecture.md`](application-architecture.md).

This plan does not implement Eve-SD, Eve Link, market history, market orders,
character data or corporation data.

## Purpose

Create an Eve-Argus static-data package that owns imported static data and
returns Eve-Argus models to every consumer.

The package must:

- import supported SDE datasets and schemas from manifest-linked files;
- validate and convert source records;
- store one Eve-Argus database for each imported release;
- retain verified older release databases;
- publish one active release;
- derive known static relationships during import;
- expose localized values through Eve-Argus models;
- prevent consumers from depending on Eve-SD SDK, models or database internals.

## Decision

Eve Argus downloads supported SDE schemas and dataset files directly from the
release manifest. Eve-SD is not actively used by Eve-Argus: do not use or
restore its SDK, database, generated models or lifecycle operations.

Eve Argus owns the static database and the consumer contract. Normal
Eve-Argus reads use the Eve-Argus static database. No package may open or query
an Eve-SD database.

The static package must not expose Eve-SD objects to other packages.

## Package boundary

Use the existing `pfmsoft.eve_argus.static` package as the implementation
boundary.

Keep the package responsible for:

- static lifecycle operations;
- direct SDE manifest, schema and dataset downloads;
- Eve-Argus database schema;
- record conversion;
- Eve-Argus static models;
- localization;
- release identity;
- pinned snapshots;
- static-derived relationships;
- static-data validation;
- source verification and rollback.

The package must provide a small public surface.
The rest of Eve Argus must call that surface instead of importing its private
repository or database modules.

Do not move all static behavior into `application`.
The static package owns static storage and static domain behavior.
Application operations coordinate it with other capabilities.

## Proposed package layout

Use this layout as a starting point. Do not create every file before its
responsibility is needed.

```text
static/
├── __init__.py          # Public operations and model exports
├── models.py            # Eve-Argus dataset record models
├── metadata.py          # Supported SDE release and build
├── settings.py          # Static paths derived from application settings
├── database.py          # Connections and schema initialization
├── catalog.py           # Retained releases and active pointer
├── lifecycle.py         # Create, sync, publish, reset and rollback
├── importer.py          # Source conversion and staged import
├── schema_checks.py     # Changelog preflight and schema comparison
├── localization.py      # Shared fallback preparation and diagnostics
├── snapshot.py          # Release-pinned typed query API
├── derived_market_groups.py
├── queries/
│   ├── types.py         # Type reads and published_type_ids()
│   ├── market_groups.py
│   ├── geography.py
│   └── blueprints.py
└── schemas/
    ├── release.sql
    ├── catalog.sql
    └── supported/       # Packaged official dataset schemas
```

Keep dataset conversion beside its query module. Split it into a separate
module only when the conversion work becomes substantial.

Keep CLI adapters outside this package. Consumers must use the public package
boundary rather than private query or database modules.

## Database layout

Add an Eve-Argus static database location to
[`EveArgusSettings`](/home/chad/Projects/pfmsoft-eve-argus/src/pfmsoft/eve_argus/settings.py).

A static database layout should support:

- one database per imported SDE release;
- an active-release identity;
- retained verified releases;
- staged import;
- atomic activation;
- rollback to a retained release;
- failed-import recovery.

Keep the exact file layout implementation-defined until the first design
review. Before implementation, document:

- the application-directory location;
- active-release storage;
- release database names;
- staging directory names;
- sidecar and lock handling;
- database recreation behavior;
- cleanup retention behavior.

Do not use the Eve-SD database as the Eve-Argus static database.

## Proposed database schema

**Proposal for review.** Use SQLite `STRICT` tables. Keep one immutable database
per imported release and a small catalog database for release selection.
Enable foreign keys on every connection.

### Release database

Store records in dataset-specific tables with typed columns defined from the
supported schemas. Use related tables for nested objects, ordered collections
and translations. Do not store dataset records as JSON.

The SQL below covers metadata and a complete market-group storage example.
Define equivalent tables for every supported dataset before importing it.
Query functions reconstruct Eve-Argus models from these tables.

### Translation table ownership

Use a separate translation table for each dataset with localized fields.
Examples include `type_translations`, `market_group_translations` and
`region_translations`.

Each translation table must:

- reference its owning record through a foreign key;
- use named columns for localized fields, such as `name` and `description`;
- identify the language;
- store import-time resolved values, without duplicate source-text columns;
- preserve the dataset's optional-field semantics.

Do not use a combined table with generic dataset, record and field identifiers.
Share language validation, fallback preparation and logging helpers across
datasets instead of duplicating that logic.

### Release tables

```sql
PRAGMA foreign_keys = ON;
PRAGMA user_version = 1;

CREATE TABLE release_metadata (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    release_id TEXT NOT NULL,
    build_number INTEGER NOT NULL CHECK (build_number >= 0),
    tenant TEXT NOT NULL,
    source_content_hash TEXT NOT NULL,
    supported_release_id TEXT NOT NULL,
    supported_build_number INTEGER NOT NULL CHECK (supported_build_number >= 0),
    model_version INTEGER NOT NULL CHECK (model_version > 0),
    derivation_version INTEGER NOT NULL CHECK (derivation_version > 0),
    imported_at TEXT NOT NULL
) STRICT;

CREATE TABLE dataset_schemas (
    dataset TEXT PRIMARY KEY,
    schema_json TEXT NOT NULL CHECK (json_valid(schema_json)),
    schema_hash TEXT NOT NULL
) STRICT;

CREATE TABLE market_groups (
    market_group_id INTEGER PRIMARY KEY,
    parent_group_id INTEGER REFERENCES market_groups(market_group_id)
        DEFERRABLE INITIALLY DEFERRED,
    has_types INTEGER NOT NULL CHECK (has_types IN (0, 1)),
    icon_id INTEGER,
    description_present INTEGER NOT NULL CHECK (description_present IN (0, 1))
) STRICT;

CREATE TABLE market_group_translations (
    market_group_id INTEGER NOT NULL REFERENCES market_groups(market_group_id),
    language TEXT NOT NULL
        CHECK (language IN ('en', 'de', 'fr', 'ja', 'ru', 'zh', 'es', 'ko')),
    name TEXT NOT NULL,
    description TEXT,
    PRIMARY KEY (market_group_id, language)
) STRICT;

CREATE TABLE market_group_paths (
    market_group_id INTEGER NOT NULL REFERENCES market_groups(market_group_id),
    position INTEGER NOT NULL CHECK (position >= 0),
    ancestor_group_id INTEGER NOT NULL REFERENCES market_groups(market_group_id),
    PRIMARY KEY (market_group_id, position),
    UNIQUE (market_group_id, ancestor_group_id)
) STRICT;

CREATE TABLE types (
    type_id INTEGER PRIMARY KEY,
    group_id INTEGER NOT NULL,
    base_price REAL,
    capacity REAL,
    faction_id INTEGER,
    graphic_id INTEGER,
    icon_id INTEGER,
    is_dynamic_type INTEGER CHECK (is_dynamic_type IN (0, 1)),
    is_repackable INTEGER CHECK (is_repackable IN (0, 1)),
    market_group_id INTEGER REFERENCES market_groups(market_group_id),
    mass REAL,
    meta_group_id INTEGER,
    meta_level INTEGER,
    packaged_volume REAL,
    portion_size INTEGER,
    published INTEGER CHECK (published IN (0, 1)),
    race_id INTEGER,
    radius REAL,
    ship_tree_group_id INTEGER,
    sound_id INTEGER,
    tech_level INTEGER,
    variation_parent_type_id INTEGER,
    volume REAL,
    description_present INTEGER NOT NULL CHECK (description_present IN (0, 1))
) STRICT;

CREATE TABLE type_translations (
    type_id INTEGER NOT NULL REFERENCES types(type_id),
    language TEXT NOT NULL
        CHECK (language IN ('en', 'de', 'fr', 'ja', 'ru', 'zh', 'es', 'ko')),
    name TEXT NOT NULL,
    description TEXT,
    PRIMARY KEY (type_id, language)
) STRICT;

CREATE INDEX types_published_type ON types(published, type_id);

CREATE INDEX types_market_group_published
    ON types(market_group_id, published, type_id);

CREATE INDEX market_group_paths_ancestor
    ON market_group_paths(ancestor_group_id, market_group_id);
```

- `release_metadata` identifies the source and the application contract used
  for this import. Use UTC timestamps in `imported_at`.
- `dataset_schemas` retains official schemas. Hash parsed schemas with a
  deterministic encoding that ignores JSON formatting and object-key order.
- `market_groups` stores the source ID, parent ID, publication-related flag
  and icon ID. `description_present` distinguishes an absent optional
  description from a present description with missing translations.
- `market_group_translations` stores only import-time resolved names and
  descriptions for each supported language.
  Queries select `name` and `description` without choosing a fallback.
  An absent optional description remains SQL `NULL`; a present description
  uses the requested translation, English or `"Undefined"`.
- `market_group_paths` stores ordered ancestor IDs, including the group itself.
  Validate cycles, path order and completeness during derivation. Localized
  path names use the prepared values for those ancestor IDs.
- The full `types` table stores `published` and `market_group_id` from each
  source record. Do not create a separate `published_types` table.
  Direct membership comes from `types.market_group_id`; descendant membership
  joins that column with `market_group_paths`.
- `type_translations` uses the same resolved-only translation pattern as
  market groups. `types.description_present` preserves optional-description
  semantics.

The first slice stores references to other datasets as integer columns, without
foreign keys to tables that are not yet imported. For example, `group_id` refers
to the separate groups dataset. Do not invent target records or reject such
references only because that dataset is outside this slice. Review foreign
keys when the owning datasets are added.

The official `types` schema makes `published`, `isDynamicType` and
`isRepackable` optional. Store absent values as SQL `NULL` and expose them as
`None`. Do not infer `False`. Optional scalar fields in these two schemas
do not accept explicit JSON null; SQL `NULL` represents source absence.

Official numeric fields use the `double` format. The proposal uses Python
`float` and SQLite `REAL` for those source values. This does not change
decimal rules in downstream calculations.

Only official schema documents remain JSON. Their JSON checks ensure valid
encoding, not full record validation against JSON Schema.

For other datasets, use native typed keys and columns, foreign keys and
ordered child tables where required. Preserve every supported source field.
Add presence indicators where SQL `NULL` alone cannot preserve the distinction
between a missing field and an explicit null value.

Import must check relationships that foreign keys cannot express, including
complete paths and consistency between source tables and derived indexes.

### Release catalog

```sql
PRAGMA foreign_keys = ON;
PRAGMA user_version = 1;

CREATE TABLE releases (
    generation_id TEXT PRIMARY KEY,
    release_id TEXT NOT NULL,
    build_number INTEGER NOT NULL CHECK (build_number >= 0),
    tenant TEXT NOT NULL,
    database_path TEXT NOT NULL UNIQUE,
    source_content_hash TEXT NOT NULL,
    imported_at TEXT NOT NULL
) STRICT;

CREATE TABLE active_release (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    generation_id TEXT NOT NULL REFERENCES releases(generation_id)
) STRICT;

CREATE TABLE import_reports (
    import_id TEXT PRIMARY KEY,
    generation_id TEXT REFERENCES releases(generation_id),
    source_release_id TEXT,
    source_build_number INTEGER,
    tenant TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('in_progress', 'completed', 'failed')),
    error_message TEXT
) STRICT;

CREATE TABLE import_dataset_reports (
    import_id TEXT NOT NULL REFERENCES import_reports(import_id),
    dataset TEXT NOT NULL,
    record_count INTEGER NOT NULL CHECK (record_count >= 0),
    PRIMARY KEY (import_id, dataset)
) STRICT;

CREATE TABLE import_fallbacks (
    import_id TEXT NOT NULL REFERENCES import_reports(import_id),
    dataset TEXT NOT NULL,
    record_key TEXT NOT NULL,
    field_path TEXT NOT NULL,
    requested_language TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('english', 'undefined')),
    PRIMARY KEY (import_id, dataset, record_key, field_path, requested_language)
) STRICT;
```

Use a distinct generation ID for each completed import. A release ID alone is
not enough because source content may be replaced under the same release ID.
Store paths relative to the Argus static-data root.

Finalize and close the staged release database before registering it in the
catalog. Then register the release and change the active pointer in one
catalog transaction. Only completed, verified databases may enter `releases`.
Rollback changes the pointer to a retained verified generation.

Filesystem changes and catalog writes are not one SQLite transaction. Define
recovery for a finalized file that was not registered. Do not overwrite a
registered release file. Retention must not remove the active database.

The catalog also serves as the metadata database for import reports.
Create an `in_progress` report before import work starts. Persist per-dataset
record counts and every forced translation fallback. Summary counts can be
queried by dataset, language and outcome from `import_fallbacks`.

Complete the report in the same catalog transaction that registers the
generation and changes the active pointer. On failure, retain the report and
diagnostics with an explicit error. An interrupted `in_progress` report is
unfinished, not successful; identify it during recovery.

Expose retained reports through a typed metadata API for later examination.
Future CLI report commands may remain stubs until their implementation phase.
Report-storage errors must surface explicitly; do not claim a report was saved
when persistence failed.

The catalog is an index, not the authority for application-supported models.
That supported release/build metadata remains packaged with the application.

### Published-type convenience query

Expose `published_type_ids()` through the static snapshot API. Query the
`types` table rather than materializing a second published-type dataset:

```sql
SELECT type_id
FROM types
WHERE published = 1
ORDER BY type_id;
```

Return a typed collection of IDs, including published types without a market
group. Consumers can use these IDs to filter other records. This query is
language-independent and uses the snapshot's pinned release.

## Release lifecycle

### Offline operation

Maintenance is user-triggered through explicit CLI commands. Do not add
automatic startup maintenance, background scheduling or automatic recovery,
imports, release switching or retention. Recovery and cleanup run only when
the user explicitly requests them.

Import, publication, rollback, reset and retention run offline. Stop all
application users of the static databases before these operations and restart
the application afterwards.

Do not implement live release switching or coordination between maintenance
and active readers in this slice. Serialize maintenance operations so two
offline commands cannot publish conflicting state.

The maintenance operation owns its source, staging and catalog connections.
It closes them before returning. After restart, each snapshot resolves the
active generation and owns a read-only connection until context exit.

Offline operation does not remove the need for atomic catalog updates or
failed-import recovery. An unsuccessful import must preserve the previous
active generation.

### Import sequence

The static import lifecycle must be:

1. Argus downloads the SDE manifest and resolves supported schema and dataset
   file URLs.
2. Argus selects its supported datasets.
3. Argus reads source release metadata.
4. Argus compares supported dataset schemas before creating a staged database.
5. Argus converts supported SDE JSONL records to Eve-Argus models.
6. Argus checks required relationships and database constraints.
7. Argus derives known static relationships in the staged database.
8. Argus verifies release identity and derivation identity.
9. Argus atomically publishes the staged database as an active release.
10. Argus retains the previous database for rollback.

The lifecycle must not activate a partially imported database.

If import or derivation fails:

- leave the active release unchanged;
- remove or retain the staging database according to the documented recovery
  policy;
- report the source release;
- report the failing dataset or derived relationship;
- report the validation or database error;
- identify the corrective action.

When a source release is incompatible:

- fail the import;
- do not fall back to Eve-SD or another legacy data path;
- do not publish old Eve-Argus models as a silent compatibility shim;
- tell the user to update Eve Argus for the new schemas or choose a compatible
  source release.

## Supported datasets

Import only datasets that Eve Argus defines and uses.

For this first implementation, include the datasets already read by current
reports and selection code:

- market groups;
- types;
- map regions;
- map constellations;
- map solar systems;
- blueprints;
- industry activities;
- dogma attributes;
- dogma effects;
- type materials;
- other datasets required by the first maintained callers.

The implementation may expand this inventory as code evidence identifies
additional requirements.

Do not build or query an Eve-SD database. Import only the supported SDE files
resolved from the release manifest.

## Eve-Argus record models

Eve-Argus database queries must return Eve-Argus records.

Do not expose generated Eve-SD `msgspec.Struct` records as the public static
database contract.

Each Eve-Argus record must represent the complete source record for its
supported dataset.

Store the complete record so that schema changes can be detected.
Do not reduce a record to only fields needed by today's reports.

Use frozen dataclasses or frozen `msgspec.Struct` values for Eve-Argus static
models.

Before selecting one representation for all datasets:

- benchmark conversion;
- benchmark database encoding;
- benchmark type and name queries;
- benchmark localized values;
- benchmark equality and copy behavior;
- compare maintenance and validation cost.

One model style is not required for every dataset.

Convert source records directly into Eve-Argus models. Do not generate or
instantiate intermediate Eve-SD models for the new import path.
Eve-Argus static models remain the public query contract.

### Proposed model names

These names are a proposal for review, not a settled implementation.

- Use singular PascalCase names ending in `Record` for dataset records.
  Examples: `MarketGroupRecord`, `TypeRecord` and `BlueprintRecord`.
- Use domain names for nested values, such as `BlueprintActivity`.
- Use `str` for a selected localized string in query models.
- Name derived values for what they represent, such as
  `MarketGroupRelationships`. Keep them distinct from source records.
- Use snake_case for fields, including `_id` and `_ids` suffixes. For example,
  convert `marketGroupID` to `market_group_id`.
- Keep models under the static package and expose supported types through its
  public boundary. Do not require consumers to import generated Eve-SD types.

### Example: market-group record

The following proposed model represents the complete `marketGroups` record in
the current generated
[Eve-SD model](../../../src/pfmsoft/eve_argus/eve_sde_msgspec/models.py).
It is a localized query result, not the database storage format.

```python
from dataclasses import dataclass


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketGroupRecord:
    """A market-group record from one static release."""

    market_group_id: int
    name: str
    has_types: bool
    description: str | None = None
    icon_id: int | None = None
    parent_group_id: int | None = None
```

For example, a query requesting German could return:

```python
MarketGroupRecord(
    market_group_id=10,
    name="Schiffe",
    has_types=True,
    description="Ships",
    icon_id=None,
    parent_group_id=None,
)
```

Here, the name is available in German and the description uses an English
fallback. Both strings were resolved during import. Store resolved values for
every supported language, without retaining separate source-text copies. Document how
optional source fields and any distinction between absent and null values are
preserved.

Market paths are derived relationships. Published type IDs are a convenience
query over `types.published`. Neither is a field in the source `marketGroups`
record. Expose both through the static snapshot API.

### Verified first-slice schemas and type model

The local Eve-SD database was inspected through `get_schema()` for release
`20261217T111834Z`, build `3857798`. These are official JSON Schemas, not
inferred shapes from generated Python models.

- `marketGroups` requires `marketGroupID`, `hasTypes` and `name`.
  Its other fields are `description`, `iconID` and `parentGroupID`.
- `types` requires `typeID`, `groupID` and `name`.
  Every other field in the model below is optional in the source schema.
- Both datasets use the same eight-language localized object.
  English is required by its official schema. Import still applies the
  agreed fallback policy without full per-record JSON Schema validation.

The existing `MarketGroupRecord` example covers all six source fields.
The following proposed `TypeRecord` covers all 25 source fields, converting
localized values to resolved strings and camelCase names to snake_case:

```python
from dataclasses import dataclass


@dataclass(frozen=True, slots=True, kw_only=True)
class TypeRecord:
    """A complete type record from one static release."""

    type_id: int
    group_id: int
    name: str
    base_price: float | None = None
    capacity: float | None = None
    description: str | None = None
    faction_id: int | None = None
    graphic_id: int | None = None
    icon_id: int | None = None
    is_dynamic_type: bool | None = None
    is_repackable: bool | None = None
    market_group_id: int | None = None
    mass: float | None = None
    meta_group_id: int | None = None
    meta_level: int | None = None
    packaged_volume: float | None = None
    portion_size: int | None = None
    published: bool | None = None
    race_id: int | None = None
    radius: float | None = None
    ship_tree_group_id: int | None = None
    sound_id: int | None = None
    tech_level: int | None = None
    variation_parent_type_id: int | None = None
    volume: float | None = None
```

Construct query models from the dataset table and the translation row for the
resolved language. No generated Eve-SD record is needed in this path.

## Localization

Define an application-wide language in Argus `config.toml` and include it in
the resolved settings snapshot. The packaged default is English (`"en"`).
Reuse the existing `Language` literal where appropriate. Validate configured
and requested values; reject unknown codes explicitly.

Static query operations accept `language: Language | None = None`.
An explicit language overrides the application setting for that query;
`None` uses the setting captured when the snapshot opens. Querying in a
different supported language must not require another import.

During import, read available source translations and store only a resolved
value for each supported language, using this order:

1. The requested translation.
2. The English translation.
3. The literal string `"Undefined"`.

Apply the resolved-only storage pattern to every dataset with localized fields.

Record every instance where a missing requested translation forces a fallback
to English or `"Undefined"` during import. Include the dataset, record ID,
field, release, requested language and fallback outcome in structured
diagnostics. An absent optional field is not a fallback.

Return fallback counts in the typed import report, grouped by dataset,
language and outcome. Log a clear summary and provide access to the individual
diagnostics without flooding normal terminal output. No forced fallback may
disappear from the counts or diagnostics.

Queries return the prepared database value as `str`; they do not choose a
fallback or log missing translations. Return optional source fields according
to their documented absence semantics rather than treating an absent field as
an empty string.

This fallback does not authorize accepting incompatible schemas or hiding
conversion failures. Report decoding, conversion and database errors
explicitly. Missing translations follow the fallback policy, not the rules
of an intermediate generated Eve-SD model.

Resolve localized market-path names with the same import-time policy. Store
the results for all supported languages, not only the language configured
during import. Do not localize at report or calculation call sites.

Pass the application language to Eve-Link requests where the endpoint and
installed API support it. Verify the endpoint contract and language-aware cache
identity; do not assume every endpoint accepts a language parameter.

## Schema compatibility

### Trust and record conversion

Treat official EVE Online records and dataset schemas as trusted source data.
Do not add full per-record JSON Schema validation to the import pipeline.
Do not add a JSON Schema validator dependency for that purpose.

This is a trust policy, not a guarantee that every import succeeds. Retain
decoding, model-conversion errors, database constraints and checks needed to
derive correct relationships. Do not silently skip records that cannot be
converted or stored.

### Retained schemas and comparison

Retain the official schemas for every supported dataset in each Eve-Argus
static database. Package a supported schema baseline with Eve Argus so that
the first import can also be checked.

Compare candidate schemas with the application-supported baseline. An old
database must not define what an updated application supports or block a new
supported import. An optional check compares the active database's retained
schemas with a candidate for diagnosis.

Start with structural equality of parsed JSON schemas. Ignore JSON whitespace
and object-key order; do not implement semantic compatibility analysis.

If a candidate schema differs from the packaged baseline or is missing:

1. Notify the user and identify the dataset, candidate release and build.
2. Report the application's supported release and build.
3. Stop import before publication and retain the active database.
4. Explain that an Eve-Argus code update may be required.

A difference does not prove incompatibility. Treat a baseline difference as
requiring review rather than guessing that it is safe. When an application
update changes the supported baseline, download and import a compatible source.
Retain the previous generation. Record-only updates with matching schemas
remain importable, even when the release ID or build number differs.

### Application-supported release and build

Add application-owned metadata for the official release whose schemas the
Eve-Argus models support. Proposed names are `SUPPORTED_SDE_RELEASE_ID` and
`SUPPORTED_SDE_BUILD_NUMBER`, exposed through a typed metadata result.

These values belong to the application release, not user configuration.
Update them and the packaged schema baseline together when Eve Argus is
updated to support new schemas.

Expose both values through the CLI, even before a static database exists.
Keep them distinct from the active database's imported release and build.
Choose the exact command and JSON shape during CLI design.

### Independent schema preflight

Provide a schema check that users can run before attempting an import.
The proposed CLI command is `eve-argus static check-schema`.
The exact options and output shape remain part of CLI design.

The check must work without an initialized Eve-Argus static database. Use
the packaged supported schemas and application-supported build number.
Source acquisition may download metadata and schemas, but the check must not
import records, change the active release or publish a database.

Run the check in this order:

1. Identify the candidate release and build.
2. Scan its official schema changelog for entries after the supported build
   and up to the candidate build.
3. Select changes affecting datasets supported by Eve Argus.
4. Compare the affected candidate schemas with the packaged baseline.
5. Report changelog entries and the schema differences found.

Distinguish a logged schema change from a confirmed schema difference. A
dataset may have changed and later returned to its supported schema.

If no relevant entries exist, report "no schema changes recorded" rather
than claiming that individual schemas were compared. If the changelog is
missing, incomplete or cannot cover the build range, compare all supported
schemas and explicitly report why the changelog shortcut was unavailable.
Use direct comparison for candidates older than the supported build too.

Return a typed report with:

- application-supported release and build;
- candidate release and build;
- changelog coverage and relevant entries;
- datasets compared;
- matching, changed and missing schemas;
- whether the check is complete;
- recommended next action.

Keep terminal formatting and exit status in the CLI adapter. Report failures
explicitly; do not turn unavailable source metadata into a successful check.
Provide a reusable operation that the CLI and import workflow can both call.

The preflight is advisory and tied to its candidate source identity. Import
must still enforce the schema comparison gate against the actual source being
imported. A previous check must not authorize a different or replaced release.

## Static-derived data

Calculate known relationships during static-dataset import.

The first required derived values are:

- complete market-group paths;
- any existing relationships already calculated for reports.

Store derived values in the Eve-Argus static database.

Do not persist a separate published-type set or membership map. Query
`types.published` and `types.market_group_id`, joining market paths when
descendant membership is needed.

Do not calculate market paths repeatedly in reports.
Do not make a cache the authority for known static relationships.

A cache may optimize access to persisted derived values.
The static database and the static package remain the authority.

For each derived dataset, record:

- source release;
- source tenant;
- source content identity;
- derivation version;
- model version;
- serialization version;
- validation result.

Derived data must pass the same staged publication and rollback lifecycle as
source records.

## Static snapshot API

The static package must expose a release-pinned snapshot context.

The snapshot must:

- open the active Eve-Argus release;
- prevent mixing source releases;
- provide Eve-Argus models;
- provide typed static-derived reads;
- accept a language override for localized reads, defaulting to the captured
  application setting;
- release database resources on context exit;
- report mismatched or missing active-release state explicitly.

Use dataset-specific query methods for the first implementation slice:

- `open_static_snapshot(settings)`;
- `type(type_id, *, language=None)`;
- `types(*, published: bool | None = None, language=None)`;
- `market_group(group_id, *, language=None)`;
- `market_groups(*, language=None)`;
- `published_type_ids()`;
- `resolve_type_market_path(type_id)`;
- `schema_compatibility(release)`.

For `types()`, apply the publication filter in SQL:

- `published=True` returns only published types.
- `published=False` returns only unpublished types.
- `published=None` returns all types.

Source records with no `published` field are included only in the unfiltered
query. They are not implicitly unpublished.

Return complete Eve-Argus type models in the requested language. Keep
`published_type_ids()` as a lightweight query that returns only IDs, without
loading complete models. Both queries use the source `types.published` field.

Raise `LookupError` for a missing single record. Return an empty dictionary
when a collection query has no matches.

### Query signatures

Use these typed query signatures on the static snapshot:

```python
def type(
    self, type_id: int, *, language: Language | None = None
) -> TypeRecord: ...

def types(
    self,
    *,
    published: bool | None = None,
    language: Language | None = None,
) -> dict[int, TypeRecord]: ...

def market_group(
    self, group_id: int, *, language: Language | None = None
) -> MarketGroupRecord: ...

def market_groups(
    self, *, language: Language | None = None
) -> dict[int, MarketGroupRecord]: ...

def published_type_ids(self) -> tuple[int, ...]: ...
```

`Language` is the shared supported-language literal. `language=None` uses
the application setting captured when the snapshot opens.

Record collection queries return dictionaries of complete Eve-Argus models,
keyed by the record ID. Apply this convention to other dataset collection
queries, using the dataset's native key type.

Build the dictionary directly from database rows, without an intermediate
list. Consumers that only need read access should accept
`Mapping[int, TypeRecord]` or the corresponding dataset-specific mapping type.

`published_type_ids()` returns an ordered tuple of IDs without loading models.

The final API must remain small and complete.

The snapshot must not expose SQLite connections or Eve-SD database objects.

## Lifecycle API

### Implemented CLI commands

The native CLI provides `init`, `import`, `generations`, `state`,
`import-reports`, `activate`, `recover`, `prune`, `validate`, `supported`, and
`check-schema`. They are implemented, not stubs.

`import` and `check-schema` require `--download` and do not accept a legacy
database `--from` or retained-source `--release`. Mutating maintenance commands
require `--offline`; restart database users afterwards. To roll back, activate
a retained, validated generation with `static activate`.

Legacy `create`, `sync`, `releases`, `rollback`, and `reset` commands and both
static-source selectors have been removed.

### Operations

The Eve-Argus static package exposes operations for:

- initialize;
- import and publish a generation;
- list retained generations and import reports;
- activate or roll back to a validated retained generation;
- recover interrupted imports;
- prune an inactive generation;
- check source schema compatibility without importing;
- validate;
- inspect active state.

Static derivation and publication occur within import, not through separate
public `derive` or `publish` commands.

Keep CLI progress, terminal output and exit status in the CLI.

Keep native source selection in a caller-supplied factory that implements the
static package's release-source contract. Do not provide an Eve-SD source
adapter or import Eve-SD internals.

## Resource ownership

Define who opens and closes each resource.

The implementation must explicitly cover:

- manifest download and staged SDE files;
- staged Eve-Argus static database;
- active Eve-Argus static database;
- snapshot connection;
- lifecycle lock;
- offline maintenance ownership and serialization;
- partial publication;
- process shutdown.

Use explicit context managers for entered resources.

Do not use process-global database connections.
Do not assume one long-lived connection across CLI processes.

## Completed migration from legacy code

The retired implementation read generated Eve-SD records and stored derived
market-group identity in the Argus dynamic database. Native static data now
comes from direct manifest-linked downloads. Those legacy reads, adapters,
and dynamic-state ownership have been removed.

The completed migration followed these bounded phases:

1. add the Eve-Argus static database path and lifecycle;
2. add Eve-Argus static record models;
3. add one import vertical slice;
4. add typed static snapshot reads;
5. add localization;
6. move market groups into the static database and add the published-type query;
7. update direct callers;
8. remove direct Eve-SD reads from Eve-Argus capabilities;
9. remove superseded dynamic-state ownership.

Remove Eve-SD compatibility shims and adapters as part of the breaking
refactor. Do not retain them as temporary bridges or permanent behavior.

## Completed caller migration

### Dynamic-database coupling removed

The retired static snapshot exposed `dynamic_connection` because derived
market-group identity lived in the dynamic database. Native `ArgusSnapshot`
does not expose or own a dynamic connection. Report collectors own their
separate market and corporation data connections.

The new static snapshot must not own or expose a dynamic database connection.
Static-derived data belongs in the Eve-Argus static database, and offline
maintenance removes the need to lock the dynamic database for static reads.

The completed caller migration:

- identified operations that used `snapshot.dynamic_connection`;
- used existing dynamic-resource helpers to open their required dynamic data;
- made those operations own and close their dynamic resources separately;
- preserved existing dynamic-data transaction and report-consistency behavior;
- removed the old static-to-dynamic lock and identity dependency after
  affected callers and tests have migrated.

Do not redesign dynamic storage as part of this work. This is a dependent
caller change, not an additional prerequisite for designing the static package.

### Migrated callers

Completed native static migrations include:

- market-history selection;
- region and system selection;
- price summaries;
- hub and station trades;
- scrapmetal;
- industry inputs;
- corporation reports;
- export commands;
- planetary interaction.

These callers now use the native static snapshot API.

They must not import:

- Eve-SD database classes;
- generated Eve-SD record models;
- Eve-SD table layouts;
- Eve-SD converter functions;
- private static repository modules.

A caller may still accept Eve-Argus static models in report functions.

## Failure behavior

Use explicit exceptions for expected failures.

Represent or report:

- active static database missing;
- staged database missing;
- release missing;
- tenant mismatch;
- release mismatch;
- source release or manifest mismatch;
- schema incompatibility;
- record decoding, conversion or storage failure;
- import-time translation fallbacks and missing translations;
- unknown language;
- corrupt database;
- missing derived data;
- stale derived data;
- partial publication;
- cache outage;
- cache corruption.

Do not silently:

- query Eve-SD as a fallback;
- substitute an older model;
- reuse stale derived data;
- default to untyped records;
- hide a partial publication.

## Testing

Write tests for all new public functions.

Use Red/Green methodology.

Mock manifest and SDE file HTTP downloads. Use native release-source fakes
where a test needs to provide already-resolved source files.
Use controlled SQLite databases for lifecycle tests.

Required test coverage:

- create a static database;
- initialize an empty database;
- stage and publish a release;
- retain the previous release;
- roll back to a retained release;
- reset a database;
- sync a release;
- same-release replacement;
- mismatched tenant;
- mismatched release;
- type collection queries with published, unpublished and unfiltered modes;
- record conversion or storage failure;
- incompatible schema;
- matching schemas across different releases and builds;
- schema differences, including fields added or removed;
- schema equality despite JSON formatting or object-key order;
- schema retention and first import against the packaged baseline;
- supported release/build metadata without an initialized database;
- supported build comparison with schema changelog entries;
- changelog-first preflight with relevant and unrelated dataset changes;
- a logged change whose candidate schema matches the baseline;
- missing or incomplete changelog with full-schema comparison;
- candidates older than the supported build;
- preflight without a static database and without publication;
- source changes between preflight and import;
- retained successful and failed import reports with dataset counts;
- persisted fallback diagnostics and queried summary counts;
- interrupted report recovery and report-persistence failures;
- requested language found;
- requested translation missing with English available;
- requested and English translations missing, yielding `"Undefined"`;
- fallback logging during import and no fallback work during queries;
- complete fallback diagnostics and summary counts for English and
  `"Undefined"` outcomes across datasets;
- English as the default when no application language is configured;
- application default and per-query override, including a change after import;
- unknown language;
- complete market-group path;
- published type membership;
- published-type convenience query excludes unpublished types and includes
  published types without a market group;
- missing market-group parent;
- market-group cycle;
- missing parent for a published type;
- stale derived data;
- corrupt database;
- staged database failure;
- partial publication;
- cache miss;
- cache outage;
- cache corruption;
- offline maintenance and snapshot opening after restart;
- snapshot lifetime and cleanup.

Compare Eve-Argus static database records against the corresponding official
SDE JSONL records and the Eve-Argus model contract.

## Validation

Use the smallest relevant test command during implementation.

The final validation should include:

- focused static-package tests;
- current static CLI tests;
- direct application caller tests;
- `uv run pytest`;
- `uv run ruff check`;
- `uv run ruff format --check`;
- `git diff --check`.

Do not assume earlier test results still apply.

## Implementation phases

### Accepted first-slice approach

Use release `20261217T111834Z`, build `3857798`, as the supported baseline.
Inspect and package its official `types` and `marketGroups` schemas.

Start with complete models and tables for these two datasets. Include
localization, market paths and publication queries in the first usable import.

Use this application-directory layout:

```text
static/
├── catalog.sqlite
├── releases/
│   └── <generation-id>.sqlite
└── staging/
```

Completed release databases are immutable. Publish a generation only after
conversion, localization and derivation succeed.

Prove one complete path: import, publish, open a snapshot, query localized
records, read published IDs and roll back to a retained generation.

### Phase 1: model and database contract

- Define Eve-Argus static record models.
- Define source metadata models.
- Define application-supported release/build metadata and packaged schemas.
- Define active-release metadata.
- Define database schema and migrations.
- Define the application language setting and import-time fallback behavior.
- Add the static database setting.

**Exit criterion:** the package can create a typed Eve-Argus static database
schema and validate sample records.

### Phase 2: import vertical slice

- Implement staged release import.
- Import a small supported dataset set.
- Compare source schemas with the supported baseline.
- Convert source records directly to Eve-Argus models.
- Retain official schemas and check required database relationships.
- Expose application-supported release and build through the CLI.
- Add the independent changelog-first schema check and its CLI adapter.
- Add atomic publication.
- Persist import reports and fallback diagnostics in the metadata catalog.
- Add rollback to a retained release.

**Exit criterion:** one release can be imported, queried and rolled back without
exposing Eve-SD database classes.

### Phase 3: localization

- Store all supported localized values.
- Prepare requested-language, English and `"Undefined"` fallbacks at import.
- Log fallbacks and missing translations during import.
- Implement requested-language lookup and per-query overrides.
- Return resolved strings without performing fallback during queries.

**Exit criterion:** snapshots can query localized Eve-Argus records under
multiple language options.

### Phase 4: static-derived relationships

- Move complete market paths into the static database.
- Query published type IDs and direct membership from the `types` table.
- Query descendant membership through the stored market paths.
- Derive and publish market paths inside the staged import lifecycle.
- Validate stale and mismatched derived data.

**Exit criterion:** market-group and published-type reads come from the
Eve-Argus static database or a static snapshot.

### Phase 5: migrate callers

- Replace direct Eve-SD reads in application and CLI callers.
- Replace generated-model imports where the public static model is the
  contract.
- Add focused caller tests.
- Update maintained documentation.

**Exit criterion:** maintained Eve-Argus callers use only the static package
boundary.

### Phase 6: cleanup

- Remove superseded dynamic derived-data state.
- Remove superseded cache-only authority.
- Remove private direct-access assumptions.
- Run full validation.
- Record migration and validation results in this prompt.

## Completion criteria

The static-data package is complete when:

- Supported SDE manifest-linked files import into Eve-Argus static databases
  without Eve-SD SDK or database dependencies.
- Each imported release has a retained, typed database.
- One release is active and release-pinned snapshots cannot mix releases.
- Database queries return Eve-Argus models.
- The public static API does not expose Eve-SD database internals.
- Complete records are converted and stored without full JSON Schema
  validation or intermediate generated Eve-SD models.
- Schema changes are detected before publication.
- Official schemas are retained and compared with the packaged baseline.
- Application-supported release and build are available through the CLI.
- Users can run a non-importing schema preflight before selecting an import.
- Localized values support requested-language lookup and documented fallback.
- Known static relationships are derived during import.
- Market paths and published type IDs are available from the static package.
- Caches remain optimization only.
- Failed import leaves the active release unchanged.
- Maintenance runs offline and the application restarts before using a new
  active generation.
- Import reports and fallback diagnostics remain available in the metadata
  database for later examination.
- Rollback activates a verified retained release.
- Static lifecycle and snapshot operations have focused tests.
- Maintained Eve-Argus callers use the static package boundary.
- CLI behavior and presentation remain at the CLI edge.
