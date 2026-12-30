# Pfmsoft Eve Argus

## Configuration and embedded apps

Argus uses `python-dotenv` for application-directory selection and `msgspec`
for strict TOML configuration validation. Directory precedence is
`--application-directory`, `PFMSOFT_EVE_ARGUS_APPLICATION_DIRECTORY` in the
process environment, `.env.dev`, `.env`, then the platform default. Empty or
bare directory values are rejected. Other settings belong in `config.toml`
inside the selected directory.

The application language is configured with `language = "en"` and defaults to
English. Supported values are `en`, `de`, `fr`, `ja`, `ru`, `zh`, `es`, and `ko`.
The Argus-owned static package uses this setting for localized queries; the
existing report and Eve-Link request paths are not yet migrated to it.

Settings resolution does not create files. CLI startup initializes missing
configuration and logging directories without replacing existing config or
opening data databases. `--help` and `--version` bypass initialization.
This refactor starts fresh; old configuration layouts are not supported.

The embedded `eve-link` app lives in `eve_link/` under the Argus directory.
Its `eve-sd` and `eve-auth` children own their configuration and storage under
that directory. Static data uses the database selected by
`eve-link`'s `eve_sd_settings`, normally `eve_link/eve_sd/sde_db.sqlite`.
Configure ESI scheduling in `eve_link/config.toml`; Argus's optional
`[default_ids]` settings are `character_id`, `corporation_id`, and
`credential_name`.

Use the embedded static-data CLI to initialize/download data and generate
models from its stored schemas:

```bash
uv run eve-argus --application-directory ./dev/app-dir util eve-sd db create --download
uv run eve-argus --application-directory ./dev/app-dir util eve-sd db sync
uv run eve-argus --application-directory ./dev/app-dir util eve-sd db models \
  --to ./dev/tmp/generated-sde --format msgspec --exercise
```

Generation refuses to overwrite existing output unless explicitly requested.
Review generated models before adding them to the Argus package; never
regenerate application source implicitly during normal startup.

## Experimental market-history package

`pfmsoft.eve_argus.market_history_new` provides an isolated, project-internal
history store and update service. It is not connected to the existing CLI or
reports. Open `HistoryStore` with a separate database path and provide an open
static snapshot and `EsiSource` to `HistoryService`. Do not use the legacy
market-history database path.

The service validates region IDs and published market type IDs against static
data. It records successful empty responses separately from unchecked pairs
and reports failures with available ESI error details. History rows, response
provenance and the rolling 10-day summary are stored together. Missing dates do
not delete earlier rows. Reads do not refresh summaries.

Only one update can run per database in a process. Multi-process coordination
is not supported. Attempt pruning is explicit and retains referenced attempts;
it does not delete history or summaries.

## Argus-owned static data

The new static package provides `open_static_snapshot(settings)` in
`pfmsoft.eve_argus.static.read_snapshot`. It reads a prepared Argus release
database without creating files or taking dynamic-database write locks.
The captured generation ID, release ID and database path cannot be changed.
Single-record reads raise `LookupError` when no record exists. Collection reads
return dictionaries keyed by record ID. `types()`, `groups()` and `categories()`
return only published records by default. Pass `published=None` to include every
record, or `published=False` to read unpublished ones. Pass `published=None` to
follow an ID from another record, which may refer to an unpublished one.
`published_type_ids()`, `market_type_ids()` and `market_group_type_ids()` return
sets of IDs without loading complete records.
`groups()`, `categories()` and `meta_groups()` return localized source records
for type relationships. `regions()` and `solar_systems()` return localized map
records. New imports include these datasets. Older retained generations remain
available for inspection. If they lack supported datasets, they cannot be read
or activated by the current app. Import a compatible generation to use it.

`market_group_paths()` returns localized root-to-leaf ID and name paths for
all market groups. Pass `group_ids` to select groups and `language` to override
the snapshot language. Each path has the `MarketGroupPath` type: a pair of ID
and name tuples. Paths are derived during import and stored in the Argus static
database, not a separate cache. An unknown group or invalid path raises an error.

`market_group_memberships()` returns a set of directly assigned published type
IDs for every market group. Groups without published types have empty sets. Pass
`language` to select which group translations to validate.

`open_release_source(database, release=None)` in
`pfmsoft.eve_argus.static.source` reads raw records from an existing Eve-SD
database in bounded pages. It pins every schema and record read to one release
and owns the source connection. Its release ID, build number and tenant cannot
be changed. It performs no download or release switch.
`download_release_source(tenant=...)` reads one official manifest and downloads
only the requested supported schemas and datasets into temporary files. It
pins an immutable release identity and streams JSONL records without creating
an Eve-SD database. Schema reads return independent copies of the downloaded
schema. Use it with `import_from_source()` to validate all required schemas
before data downloads.
`temporary_release_source(tenant=..., source=...)` prepares an isolated source
from a caller-owned Eve-SD client or local release directory. It closes the
source and removes its temporary database when its context exits. The caller
must close the client. A hard interruption may leave temporary files behind.
Both source download APIs accept a progress callback that receives the public
`SourceProgress` event (`dataset`, `asset_type`, `completed` and `total`).
The event has the same shape for manifest downloads and Eve-SD-backed sources.

The Python offline import API is `import_release(settings, source=source)` in
`pfmsoft.eve_argus.static.importer`. Use an owned `open_release_source()` context
for the source. The application must be stopped during import and restarted
afterwards. Import stages and verifies a release database before registering
it, completing its report and selecting it in one catalog transaction.
Custom `ReleaseSource` implementations can raise `SourceDatasetNotFoundError`
when a schema or dataset is absent. Existing Eve-SD missing-dataset errors
remain supported. The downloaded source raises this error for datasets outside
its supported subset, including the schema changelog. Default Python preflight
then compares all supported schemas without downloading dataset records.
Alternatively, pass a source context to
`import_from_source(settings, source=context)`. It enters and closes the
context and reports whether a cleanup failure occurred after publication.
Publication requires the staging and release directories to be on the same
filesystem and support hard links. It never replaces an existing release file.

Catalog reports retain dataset counts, fallback counts grouped by dataset,
requested language and outcome, and every translation fallback. Imports log
one fallback summary; individual diagnostics remain in the report. Failed
publication preserves the previous active generation. Staging files or
unregistered release files may remain after failure.

Use the explicit Argus-owned commands during offline maintenance:

```bash
uv run eve-argus static supported
uv run eve-argus static check-schema
uv run eve-argus static check-schema --download
uv run eve-argus static check-schema --against-active
uv run eve-argus static init --offline
# Download required files and import the latest release:
uv run eve-argus static import --download --offline
# Or import from the configured Eve-SD database:
uv run eve-argus static import --offline
# Or import a retained release from another existing Eve-SD database:
uv run eve-argus static import --from /path/to/source.sqlite --release RELEASE_ID --offline
uv run eve-argus static generations
uv run eve-argus static state
uv run eve-argus static import-reports
uv run eve-argus static import-reports --import-id IMPORT_ID
uv run eve-argus static import-reports --summary
uv run eve-argus static import-reports --summary --import-id IMPORT_ID
uv run eve-argus static validate --generation GENERATION_ID
uv run eve-argus static activate --generation GENERATION_ID --offline
uv run eve-argus static recover --offline
uv run eve-argus static prune --generation GENERATION_ID --offline
```

`--offline` confirms that all database users are stopped. Restart them after
initialization, import, activation, recovery or pruning. Argus initialization
creates an empty catalog without replacing an existing one; import also
initializes a missing catalog automatically. `init` uses Argus storage by default;
use `--legacy-static` to initialize the legacy database instead. Configure the
application tenant and import a generation before using the default readers.
There is no automatic migration or fallback to the legacy database. These commands
do not synchronize or mutate an existing Eve-SD source database. `--download`
fetches one manifest for the configured tenant and checks all required schemas
before downloading the required JSONL datasets. It removes temporary files after
success or a handled failure. Downloads shorter than the declared HTTP content
length, truncated gzip streams and malformed HTTP responses are retried. If
they still fail, the active generation is preserved. An interrupted process may
leave files in the system temporary directory.
Manifest acquisition failures occur before an Argus import report is created;
later failures are recorded in an import report.
Read commands do not initialize a missing catalog.
Recovery marks interrupted imports as failed and lists staged and unregistered
entries for inspection. It does not remove, register or activate files.
Validation checks a retained generation's identity, SQLite integrity and
relationships, schema hashes, translations and derived market paths. It does
not authenticate the source data or switch generations. Activation runs the
same checks before switching and leaves the current generation active if any
check fails. It requires an existing catalog and does not initialize one.
Python callers can use `select_release()` or `rollback_release()` with an
explicit generation ID during offline maintenance.
Snapshot reads validate derived market paths before using them and reject
missing required translations instead of returning partial records or paths.
Pruning removes exactly one inactive generation. It preserves import diagnostics
and records the removed ID as `retired_generation_id`. It never removes the
active generation. If file removal fails after catalog update, recovery lists
the unregistered file for inspection.

Import-report summaries return grouped fallback totals without loading or
printing individual diagnostics. Python callers can use
`import_report_summary()` and `list_import_report_summaries()`. Omit
`--summary` to inspect individual diagnostics.

Imports, activation and snapshot reads require the tenant configured by the
embedded Eve-SD `default_tenant`. Configure that tenant before importing another
cluster's source; mismatches fail explicitly and failed imports retain reports.
For a broken record relationship, the import error identifies the affected
table, SQLite rowid, parent table and foreign-key index. An incompatible schema
error identifies the candidate and supported release and build numbers; it
asks you to update Eve Argus or choose a compatible Eve-SD release. An
unsupported source is not imported. You can continue using the active
generation while it remains compatible with your installed app.
Optional source fields may be absent, but explicit null values are rejected
when the supported schema requires a non-null value.
Imports also reject unexpected top-level record fields rather than dropping
them. They reject supported schemas with top-level fields the converter cannot
store, even when the source has no records for that dataset. Out-of-range
numeric values fail the import and retain a failed report.
These conversion checks are not full JSON Schema validation.

`static check-schema` reads candidate metadata, the official `_schemaChangelog`,
and required schemas from an existing Eve-SD database. It accepts the same
`--from` and `--release` options as import. Alternatively, use `--download` to
compare all required schemas from the latest remote manifest without reading
the changelog or downloading any dataset files. Neither mode publishes an Argus
database. Add `--against-active` to also
compare all candidate schemas with the active generation. This requires an
existing active generation and returns separate `baseline` and `active` JSON
objects. A confirmed difference in either comparison returns a nonzero exit.
An active-only difference is diagnostic; it does not prevent an import that
matches the packaged baseline.

The advisory JSON report identifies changelog coverage and actual comparisons.
The remote mode reports changelog coverage as `not-checked`.
Missing, incomplete or out-of-range history causes a full supported-schema
comparison. No relevant entries means "no schema changes recorded", not that
all schemas were compared. A confirmed difference returns a nonzero exit.
Import always checks its actual source against the packaged baseline again.
Schema comparison distinguishes JSON Booleans from numbers, including in
nested values.
When an app update changes a supported schema, download a compatible Eve-SD
release and import it. Use `--download` to acquire the latest release, or use
an existing Eve-SD database. A successful import retains the old Argus
generation. A failed import keeps the previous generation selected.
If source cleanup fails after publication, the command identifies the
generation it activated rather than claiming the import was rolled back.
If import and cleanup both fail, it reports both errors.
If that generation is incompatible with the current app, its records remain
unavailable until a compatible import succeeds.

To prepare a source without changing the legacy database, create a separate
Eve-SD database. Choose a new file in an existing directory and use the tenant
configured for Eve Argus:

```bash
uv run eve-sd db create --db /path/to/separate-source.sqlite --tenant tranquility --download
uv run eve-argus static check-schema --from /path/to/separate-source.sqlite
uv run eve-argus static import --from /path/to/separate-source.sqlite --offline
```

For a later release, update that separate source with
`uv run eve-sd db sync --db /path/to/separate-source.sqlite`, then repeat the
check and import. Stop all Eve Argus processes before the offline import. Do not
use this direct sync command on the legacy source: its lifecycle also coordinates
legacy derived data.

Static record reads and activation reject retained schemas that differ from or
are missing from the current packaged baseline. Schema comparison remains
available to inspect an older generation without reading its records.
Keeping an old generation does not automatically downgrade the app or restore
other application data.
Python callers can use `snapshot.schema_compatibility(candidate_schemas)` to
compare schemas without changing the generation, or
`check_active_schema(source, snapshot=snapshot)` to read them from a pinned
source. These checks do not validate the source tenant or records.

Python callers can import records, reports and operations from
`pfmsoft.eve_argus.static`. Snapshots pin one generation and capture the
application language:

```python
from pfmsoft.eve_argus.static import TypeRecord, open_static_snapshot

with open_static_snapshot(settings) as snapshot:
    types_by_id: dict[int, TypeRecord] = snapshot.types(published=True)
    activities_by_id = snapshot.industry_activities()
    materials_by_type_id = snapshot.type_materials()
    blueprints_by_type_id = snapshot.blueprints()
```

Do not use the snapshot after its context closes. Argus queries do not open
the source or dynamic database. Opening a snapshot checks that the release
file's identity and model version match the selected catalog entry. Before
reading records, it checks the retained schemas against the current baseline.
Industry activity names and descriptions are unlocalized in the official data.
Blueprint material and product IDs preserve official references,
including IDs absent from the source types dataset.
Dataset records use the `Record` suffix. Nested blueprint models use
`Blueprint_Activity`, `Blueprint_Material`, `Blueprint_Product` and
`Blueprint_Skill`; type-material models use `TypeMaterials_Material` and
`TypeMaterials_RandomizedMaterial`. Update imports that used their previous
`Record`-suffixed names.

**Migration in progress:** the old `static create`, `sync`, `rollback`, `reset`
and `releases` commands still manage the legacy Eve-SD-backed workflow.
Market-group and type exports use the Argus generation by default:

```bash
uv run eve-argus export market-groups --to ./dev/tmp/market-groups
uv run eve-argus export market-groups --language de --to ./dev/tmp/market-groups-de
uv run eve-argus export types --to ./dev/tmp/types
uv run eve-argus export types --language de --to ./dev/tmp/types-de
```

These paths preserve the existing export fields and use imported translations
and stored market paths. Market-group export includes direct published-type
memberships. Omit `--language` to use the application setting. Missing Argus
storage or datasets are errors, not requests to fall back to Eve-SD. Export,
report and fetch commands accept `--legacy-static` to select the previous
source explicitly. `--argus-static` also selects the default Argus source; do
not combine the options. Python application functions use Argus by default
and accept `argus_static=False` to select the legacy source.

Price summaries, history summaries, planetary operations, hub trades, station
trades, scrapmetal and industry reports also use Argus by default:

```bash
uv run eve-argus reports price-summaries --region-id 10000002 --to ./dev/tmp/prices
uv run eve-argus reports history-summary --region-id 10000002 --to ./dev/tmp/history
uv run eve-argus reports planetary-operations --to ./dev/tmp/operations.html
uv run eve-argus reports hub-trades --to ./dev/tmp/hub-trades
uv run eve-argus reports station-trades --to ./dev/tmp/station-trades
uv run eve-argus reports scrapmetal --to ./dev/tmp/scrapmetal
uv run eve-argus reports industry --system-id 30000142 --type-id 34 --to ./dev/tmp/industry
```

These paths use the configured application language and do not fall back to
Eve-SD. They read stored market orders or history without holding the legacy
static lifecycle lock.

Market-history selection uses Argus for all modes:

```bash
uv run eve-argus fetch market-history --hubs --industry-types
```

It uses one Argus generation, never falls back to Eve-SD and releases the
snapshot before ESI requests. Discovery and history requests use the language
captured with the selection. Industry mode requires blueprints; scrapmetal mode
requires type materials. Older generations missing these datasets must be
reimported.

Corporation blueprint and industry-job reports also use Argus static data:

```bash
uv run eve-argus reports corporation-blueprints --corporation-id 98000001 --to ./dev/tmp/blueprints
uv run eve-argus reports corporation-jobs --corporation-id 98000001 --to ./dev/tmp/jobs
```

They still resolve corporation and station names through ESI using the
configured language.
Market-order fetch requests also carry the configured ESI language; stored
order data contains no localized names. The same applies to market-history,
market-price, industry-index and corporation snapshot fetches.

See the [static implementation plan](dev/prompts/application-architechture/eve-argus-static-data.md)
for the current boundary and next steps.

## Existing static database access

Argus uses eve-sd through eve-link. The generated msgspec package in
[`eve_sde_msgspec`](src/pfmsoft/eve_argus/eve_sde_msgspec) represents
SDE release `20261217T111834Z`. The legacy lifecycle commands manage
the configured eve-sd database, rebuild a release-keyed market-group cache,
and record its identity in the dynamic database. This cache is not used by the
Argus-owned static path. With `--legacy-static`, market-group and type
exports, market-order and market-history selection, and the price, history, planetary
operations, station trades, hub trades, scrapmetal, corporation-blueprints,
corporation-jobs, and industry reports use this Eve-SD database.

```bash
uv run eve-argus static create --download
# Or create from a complete, previously downloaded release:
uv run eve-argus static create --from /path/to/release
# Alternatively initialize an empty database, then populate it:
uv run eve-argus static init --legacy-static
uv run eve-argus static sync --from /path/to/release
uv run eve-argus static sync
uv run eve-argus static releases
uv run eve-argus static rollback --release RELEASE_ID
uv run eve-argus static reset --from /path/to/release
uv run eve-argus static reset --download
```

Create and init refuse to overwrite a database. Reset replaces it with a
freshly populated database and discards its retained release history. Local
release files do not identify their tenant; supply files for the database's
tenant. Use only Argus commands to modify the legacy static database. The
standalone eve-sd CLI can still download release files separately.

Argus static CLI commands serialize through the dynamic database. Close other
programs and database connections before resetting, including read-only SQLite
connections: a reader need not create a sidecar file. Reset also refuses existing
SQLite sidecars.
The new `open_snapshot` access boundary pins the current release under that
same lock, validates requested records, and rejects a derived cache from
another release. Consumers must finish using it before the context closes; any
dynamic writes made in the context must use its connection without committing
or rolling back it independently.
If a sync or rollback changes the current release but rebuilding fails, the
command reports the active release; correct the issue or explicitly roll back
to a compatible retained release. A reset validates its staged market-group data before replacement, including
when the release ID is unchanged. A failure after replacement may require the
same manual recovery. Embedded `eve-sd` database changes do not rebuild the
Argus-derived cache; run `eve-argus static sync` before using reports that
require it.

Python callers can use the coordinated lifecycle operations without CLI output:

```python
from contextlib import nullcontext
from pathlib import Path
from pfmsoft.eve_argus.application.static import sync_static

result = sync_static(
    settings, source=lambda tenant: nullcontext(Path("/path/to/release"))
)
```

`initialize_static`, `create_static`, `list_static_releases`, `rollback_static`,
and `reset_static` are also available. Source factories receive the database
tenant and return a context manager for a local path or an `SdeClient`;
callers must ensure local releases match that tenant. The operations hold the
same lifecycle lock and report partial publication failures as the CLI does.

To update the generated models, use a populated eve-sd database:

```bash
uv run eve-sd db models --db /path/to/sde.sqlite --to /path/to/output \
  --format msgspec --exercise
```

Copy the resulting `eve_sde_msgspec` package into
`src/pfmsoft/eve_argus/`, run `uv run ruff check --fix` and
`uv run ruff format` on that package, and run the relevant converter and
application tests. Review changes affecting datasets Argus uses. Model updates
require corresponding Argus code/test updates and a new Argus point version.
Older releases with incompatible schemas are not supported after a model
update. Invalid record loads fail with guidance to update to the latest SDE
release, rather than falling back to another model or changing data automatically.

Historical proof scripts may still refer to the retired static SQL store and
are not supported against the release database. The default pytest suite runs
the maintained tests under `tests/`, not historical proof-script tests.

## Reusable market operations

`collect_history_summaries()` reads stored history and the current static
release and returns typed reports without writing files:

```python
from pfmsoft.eve_argus.application.history_summary import collect_history_summaries
from pfmsoft.eve_argus.settings import get_settings

settings = get_settings()
reports = collect_history_summaries(settings, region_ids=(10000002,), period_days=10)
```

The operation opens and closes its own history connection and static snapshot.
It preserves region order, removes duplicates, and raises an error for an
unknown region or invalid options. An optional `on_event` callback receives
typed `starting` and `empty` events; stale-history status is part of each
report row. Input databases must already be populated and the derived
market-group cache must match the current static release.

`collect_regional_price_summaries()` collects prices for region and system
scopes from stored orders without writing report files:

```python
from pfmsoft.eve_argus.application.price_summaries import (
    collect_regional_price_summaries,
)

reports = collect_regional_price_summaries(
    settings, region_ids=(10000002,), system_ids=(30000142,)
)
```

Duplicate scopes are removed; reports are grouped by region in first-seen
order. Each includes its source timestamps, stale status, and static release ID.
Every selected region must have stored orders. The collector opens and closes
its own read-only order connection and release-pinned static snapshot, holding
the dynamic database's static lifecycle write lock during collection and
optional synchronous callbacks. A preparation event exposes all selected
sources before order books are read, allowing callers to preflight outputs.

For market orders, open `EveArgusResources` and call `fetch_market_orders()`
within the same async context:

```python
from pfmsoft.eve_argus.application.market_orders import fetch_market_orders
from pfmsoft.eve_argus.eve_argus import EveArgusResources

async with EveArgusResources(settings) as resources:
    results = await fetch_market_orders(
        resources,
        region_ids=(10000002,),
        compatibility_date=settings.compatibility_date,
    )
```

The caller owns the resource context. The operation returns one typed result
per processed region, stops on a failed update or missing response, and emits
optional typed progress events. Inspect each result's update status and
`order_count`; no terminal output or file export is performed.

The same caller-owned resources support the other snapshot updates:

```python
from pfmsoft.eve_argus.application.snapshot_updates import fetch_markets_prices

async with EveArgusResources(settings) as resources:
    result = await fetch_markets_prices(
        resources, compatibility_date=settings.compatibility_date
    )
```

`fetch_industry_systems`, `fetch_corporation_blueprints`, and
`fetch_corporation_jobs` are also available from that module. Corporation
updates require corporation ID, character ID, and credential name. Inspect
`result.update.status` and the response state, including missing responses;
`record_count` is available only for newly stored data. An optional
synchronous callback receives the update before the count is read.

For explicitly selected history types, the same resource context supports
regional bulk updates:

```python
from pfmsoft.eve_argus.application.market_history import fetch_market_history

async with EveArgusResources(settings) as resources:
    result = await fetch_market_history(
        resources,
        region_ids=(10000002, 10000043),
        type_ids={34, 35},
        compatibility_date=settings.compatibility_date,
    )
```

Regions run in order with independent failure limits. Inspect `result.regions`
and `result.totals` for updates, failures, cancellations, and unstarted work;
optional typed events report regional starts, completed pairs, and finishes.
The fetch operation takes already selected IDs. On cancellation, in-flight work
is cleaned up before cancellation propagates.

To select IDs against static data or discover active types, prepare a selection
and fetch the selected types for each region:

```python
from pfmsoft.eve_argus.application.market_history import fetch_selected_market_history
from pfmsoft.eve_argus.application.market_history_selection import (
    HistorySelectionRequest,
    SelectionMode,
    prepare_history_selection,
)

request = HistorySelectionRequest(
    region_ids=(10000002, 10000043),
    mode=SelectionMode.ACTIVE,
    include=frozenset({4}),
)
selection = prepare_history_selection(settings, request=request)
async with EveArgusResources(settings) as resources:
    result = await fetch_selected_market_history(
        resources,
        selection=selection,
        compatibility_date=settings.compatibility_date,
    )
```

`prepare_history_selection()` validates and copies records from one static
release, then closes the snapshot before network requests. Its `release_id`
identifies that selection's source; later static updates do not alter the
copied selection. Modes also support explicit, validated, market, industry,
and scrapmetal selections. Active and industry results identify unknown type
IDs and counts excluded as unpublished or nonmarket; callers decide how to
present warnings. `fetch_selected_market_history()` discovers and fetches each
unique region in order, and returns regional results, aggregate totals, and
discovery failures. Each regional result includes its selection and fetch
summary. It continues after active-discovery `ValueError`, `OSError`, or
`RuntimeError` failures; other exceptions propagate. Optional events include
discovery, resolved selections, and fetch progress. Callers must inspect both
`result.discovery_failures` and `result.totals.failed`. For separate selection
and fetch steps, `resolve_history_region()` remains available; active selection
requires an ESI client.

## Planetary Industry operations and unit costs

To generate the Planetary Industry report, run:

```bash
uv run eve-argus reports planetary-operations --to ./reports/planetary-operations.html
```

Open the single HTML file directly in a browser. It includes Extraction,
P1/P2/P3 Inputs, P4 Buy/Build, Factory Planner, Market Prices, Market History, PI Stats, and
Factory Plans, with no companion files
or network requests. It uses the latest locally stored The Forge order
snapshot (Jita **system** and The Forge region) and per-material ten-day
Forge history windows where available. `--overwrite` replaces an existing
report; `--quiet` keeps warnings and errors visible.
Its embedded price and history reports include the current static release ID.

Python callers can collect the same structured inputs without writing HTML:

```python
from pfmsoft.eve_argus.application.planetary_operations import (
    collect_planetary_operations,
)

report = collect_planetary_operations(settings)
```

The collector opens and closes its own read-only order/history connections and
release-pinned static snapshot. The snapshot holds the dynamic database's
static lifecycle write lock during collection. It requires stored The Forge
orders; missing history produces empty history rows. An optional `generated_at`
controls freshness checks.

Factory Planner compares two colony layouts using the workbook's building and
link budgets. Change the Command Center, planet radius, optional extra link
distance, and building counts to see CPU, powergrid, and setup cost update.

**Calculated Costs** compares route costs against a selected market basis.
The **Source operation** filter defaults to **ALL** and keeps any checked
rows when you change the filter.
Use **Export Selected** to save one calculated cost per material and
**Clear Selected** to uncheck all rows without changing saved costs. The
**Exported Costs** view retains those values for the browser tab session
and downloads the full list as `pi-unit-costs.json`:
later exports update selected materials without removing the others. Clear
resets the saved list but does not delete downloaded files.

The former `reports planetary-interaction` command has been retired. Use the
single-file `reports planetary-operations` report instead.

### Reusable Python PI tools

The [PI package](src/pfmsoft/eve_argus/pi) provides a validated local P0-P4 recipe
catalog, pure unit-cost calculations, compact automatic production scenarios,
and grouped comparisons.

- [Catalog](src/pfmsoft/eve_argus/pi/catalog.py): `load_catalog()` returns the
  83 material definitions. `mining_planet_types()` derives P1/P2 single-planet
  resource eligibility from raw-resource co-occurrence, not extraction capacity.
  The source is the local PI reference, not independently verified live game data.
- [Costing](src/pfmsoft/eve_argus/pi/costing.py): `mined_source()` quotes zero-cost
  extraction/local refining with optional final export; `calculate_stage()`
  consumes explicit input quotes and returns a per-cycle breakdown and reusable
  unit price. Neither function reads databases or accesses the network.
- [Scenarios](src/pfmsoft/eve_argus/pi/scenarios.py): `build_scenario_graph()`
  represents market, mining, and manufacturing alternatives using documented
  dataclasses. It shares material dependencies and includes both local and
  exported intermediate production. Supply explicit off-planet market quotes on
  one price basis; absent quotes become explicitly unavailable alternatives.
  `scenario_counts()` returns exact total/complete combination counts,
  `iter_scenarios()` expands outcomes lazily, and `best_scenario()` finds a
  cheapest complete outcome without exhaustive enumeration. Set `manufacture=True`
  to require manufacturing the root product; `False` also includes its market
  and mining sources. Root outputs are always off-planet.
- [Station-based market inputs](src/pfmsoft/eve_argus/reports/pi_market_inputs.py):
  `collect_pi_market_inputs()` resolves Jita's primary station from the market-hub
  model and collects separate buy-5%, sell-5%, and ten-day regional-history
  references for every catalog material. Supply the selected order response and
  matching dataset, generation time, and an optional `RegionalHistory` lookup.
  The collector performs no database reads or refreshes itself; callers supply
  the lookup. `prices_for()` returns quotes on one market basis. Missing prices,
  history coverage, regional average daily volume, source timestamps, and
  freshness warnings remain explicit. No other market-hub data is required.
- [Grouped comparisons](src/pfmsoft/eve_argus/pi/comparisons.py):
  `calculate_grouped_comparison()` expands manufacturing above a chosen starting
  tier and consumes shared off-planet quotes at that tier or below. For example,
  a P2-starting P3 can consume one bought P2 and one exported P1-manufactured P2
  without expanding either quote again. Choose the intermediate customs boundary
  explicitly. `build_grouped_comparisons()` produces the workbook's seven tier
  groups: P0-to-P1, P1-to-P2/P3/P4, P2-to-P3/P4, and P3-to-P4 (105 comparisons
  for the full catalog). Direct lower-tier recipe ingredients are retained.

Use `Decimal` prices and a fractional effective customs rate (`Decimal("0.1")`
for 10%). `CostBoundary.OFF_PLANET` input quotes incur import tax;
`CostBoundary.ON_PLANET` explicitly means local to the consuming stage.
Choose `export_output=True` to include output export tax, or `False` when the
output stays on the same planet for another stage. Reuse the returned
`StageCost.output` as an input quote without charging its previous export again.
All purchased inputs and reused upstream quotes must share the declared market
price basis, and tax-dependent sources must share the customs rate.

For example, purchasing 3000 P0 at 1 ISK/unit, importing at 10%, and exporting
the 20 refined P1 costs `(3000 + 600 + 800) / 20 = 220` ISK/P1.
Freely mined/refined P1 exported at the same rate costs 40 ISK/P1; eligible
freely mined/refined P2 costs 720 ISK/P2. No mining cost, inferred factory capacity,
sales tax, or transport fee is included. Missing prices retain explicit reasons
and propagate unknown totals rather than partial quotes.

Grouped comparisons keep sales valuation separate from acquisition pricing.
`estimate_production()` takes a comparison and `Decimal` completed
`cycles_per_hour`; output quantity times that rate gives units/hour. Hourly,
daily, and 30-day profit estimates assume continuous operation and do not certify
a factory layout or market fills. Changing the rate never changes unit cost.
Each stage breakdown is per that stage's recipe cycle; embedded upstream costs
must not be added again when displaying a route.

Mining-derived graph sources are exported prices, never implicitly free inputs
on an arbitrary factory planet. Best-scenario comparisons include input import
taxes: a lower off-planet quote can be more expensive than a local intermediate.
Unavailable and expensive alternatives remain in the graph even when a best
complete result exists. A `None` best result explicitly means no complete
eligible route; inspect the retained source reasons.

Concrete combinations grow rapidly: the full catalog uses 83 material nodes and
273 source/production branches, while some P4 roots represent more than
532 quadrillion structural combinations. Use counts, best selections, or bounded
iteration instead of converting a full P4 iterator to a list. Counts distinguish
routes/source choices, not distinct monetary totals. Sale-price comparison stays
separate so an acquisition graph can be reused with different output valuations.

See the [PI operations plan](dev/prompts/pi-html-view.md) for the current report
and the [historical PI design](dev/prompts/planetary_interaction.md) for the
original Python calculation assumptions.

## Export market groups

```bash
uv run eve-argus export market-groups --to ./exports
```

Exports all market groups from the locally current release of the Argus static
database, including paths and published type membership from the dynamic cache.
The export uses a coordinated snapshot; no network requests, credentials, or
data refresh are required.

The destination directory is created if needed and receives:

- `market-groups-release-{RELEASE}.json`: the complete dataset keyed by market-group ID,
  with native JSON arrays for `int_path`, `str_path`, and `types`.
- `market-groups-release-{RELEASE}.csv`: one row per market group, with all record fields.
  `str_path` uses the default `/`-joined string path. The other container fields
  (`int_path`, `types`) contain JSON strings, including `[]` for empty containers,
  rather than Python representations.

`{RELEASE}` is the locally current release ID, including after rollback.
Both outputs are UTF-8. JSON is ordered by market-group ID; CSV rows are sorted
by the rendered `str_path` string. CSV uses standard quoting
and LF record terminators, preserves embedded newlines, writes booleans as
`True` / `False`, and represents absent scalar values as empty cells. JSON uses
`null` for absent values. An empty dataset produces `{}` and a header-only CSV.
Use `--overwrite` to replace existing files and `--quiet` to suppress success
messages without hiding errors. Missing sources and existing outputs fail before
writing either file; filesystem failures during writing may leave partial output
and return a nonzero exit status.

## Export types

```bash
uv run eve-argus export types --to ./exports
```

Exports published types from the locally current static release to
`types-release-{RELEASE}.csv`. Use `--include-unpublished` to include unpublished
types. The CSV is UTF-8, has one row per type sorted by type ID, and includes
group and category IDs/names, market-group and meta-group names, and the
slash-separated market-group path. SDE fields use their generated names
(such as `typeID` and `groupID`); linked names and paths use snake case.
`description` is the final column. Missing optional fields are empty cells.

The export uses a coordinated snapshot; no network requests, credentials, or
data refresh are required. The destination directory is created if needed. Use
`--overwrite` to replace an existing export and `--quiet` to suppress success
messages without hiding errors.

## Fetch market history

```bash
uv run eve-argus fetch market-history --region-id 10000002 --type-id 34
```

Fetches history into the configured market-history database. Supply at least one
region with `--region-id`, `--from`, `--hubs`, or a combination, and exactly one
type-selection mode:

| Mode                 | Candidate types                                                                                    | Market-group filters |
| -------------------- | -------------------------------------------------------------------------------------------------- | -------------------- |
| Repeated `--type-id` | Explicit IDs, including unpublished, nonmarket, and unknown types                                  | Not allowed          |
| `--from <file.json>` | The file's `type_ids`; each must be a published, market-listed static type                         | Not allowed          |
| `--active`           | Published, market-listed active types discovered independently for each region                     | Allowed              |
| `--market-types`     | Published types listed in static market groups                                                     | Allowed              |
| `--industry-types`   | Published, market-listed blueprint IDs plus materials and products across all blueprint activities | Allowed              |
| `--scrapmetal`       | Published types listed in static market groups and appearing as fixed type-material parents or components | Allowed          |

Explicit regions run in command-line order, followed by `--from` file regions,
then hub regions for Jita, Amarr, Dodixie, Hek, and Rens, with duplicates removed. Types are deduplicated
and scheduled in ascending numeric order within each region; completion order
can differ. Explicit types apply to every selected region.

```bash
# Explicit types across multiple regions
uv run eve-argus fetch market-history \
  --region-id 10000002 --region-id 10000043 --type-id 34 --type-id 35

# Active regional types, restricted by market-group subtrees
uv run eve-argus fetch market-history \
  --hubs --active --include 4 --exclude 187

# Published market-listed types, with configurable execution limits
uv run eve-argus fetch market-history \
  --hubs --market-types --include 4 --include 9 --exclude 187 \
  --workers 25 --failure-limit 10 --progress plain

# Industry-related types from the static blueprints dataset
uv run eve-argus fetch market-history \
  --hubs --industry-types --include 4 --exclude 187

# Reprocessing inputs and recovered materials from static type materials
uv run eve-argus fetch market-history \
  --hubs --scrapmetal --exclude 1031 --exclude 1032 --exclude 1034

# Regions and types from a selection file
uv run eve-argus fetch market-history --from ./selection.json
```

### Selection files

`--from` (for both `fetch market-history` and `fetch market-orders`) reads a JSON
file whose top level is an object:

```json
{"region_ids": [10000002, 10000043], "type_ids": [34, 35, 36]}
```

`region_ids` is a non-empty list of integers and is always required.
`type_ids` is required (non-empty) by `market-history` and ignored by
`market-orders`, so one file can serve both commands; other keys are ignored.
Booleans and numeric strings are rejected, and duplicates are removed in file
order. Every region must exist in the static map-regions dataset, and every
history type must be published and listed in a market group. Malformed files and
invalid IDs are usage errors (exit status 2) reported before any requests; ID
errors list unknown, unpublished, and nonmarket IDs separately.
Market-order file regions are validated against the current local static release
before fetching; incompatible static data produces an error instead of fetching.
Explicit `--region-id` and `--hubs` selections do not require static data.
Market-history selection and failure labels use one current local static release.
Its required static inputs are read before requests begin, without holding the
static lifecycle lock during ESI calls. An incompatible schema or a stale derived
market-group cache stops applicable selections with an error.

Industry selection requires a populated static blueprints dataset. It collects
each blueprint's own type ID, materials, and products from copying, invention,
manufacturing, reactions, material research, and time research. Skill-only IDs
are not included. IDs are deduplicated across blueprints and activities before
filtering, and the resulting selection is fetched for every selected region using
the same regional execution limits as the other modes. Missing blueprint data is
an explicit error before any history requests.

Scrapmetal selection requires populated static types, market groups, and fixed
type materials. It includes both primary type IDs (including parents with empty
component lists) and component material IDs, then intersects them with published
types listed in market groups. Randomized-material definitions are not included.
The deduplicated selection is reused for every selected region. Market-group
exclusions are optional, not implicit; missing type-material data is an explicit
error, while an empty eligible intersection is a successful no-op.

### Selection and filters

Regions are validated against the static map-regions dataset before network
requests. The original explicit single-pair invocation still permits regions
missing from static data; failures label them `Unknown region`.

`--include` and `--exclude` may be repeated with `--active`, `--market-types`,
`--industry-types`, and `--scrapmetal`, but not `--type-id` or `--from`. Includes form a union of market-group
subtrees, including each group's directly assigned types. Excludes apply afterward,
regardless of option order, and always win. Filters only remove candidates; they
never introduce inactive or otherwise unselected types. Unknown groups, missing
required static datasets, and inconsistent market paths fail before network
requests. An empty selection is a successful regional no-op.

All generated selections (`--active`, `--market-types`, `--industry-types`, and
`--scrapmetal`)
require published types with known market membership. Types with no
`market_group_id` and IDs missing from the static types dataset are excluded,
even without include/exclude filters. Unknown active/industry IDs produce a
warning, even with `--quiet`; routine output counts excluded unpublished types
and nonmarket/unknown types separately. Explicit `--type-id` requests remain
unrestricted.

Market selection requires populated static market groups and types. Active
selection uses ESI's paginated regional market-types endpoint, not every type
with historical trades. Industry selection follows the same publication,
market-membership, and filter rules as active selection. Unfiltered active and
industry selections use the types dataset to establish market membership and
do not require loading market groups.

For example, `--industry-types --exclude 2` excludes the Blueprints & Reactions
market-group subtree. Nonmarket blueprints (including many Tech II blueprints)
are also excluded because they have no market-group assignment, rather than
being treated as members of group 2.

### Execution, limits, and output

Regions run sequentially using a shared ESI client and resource lifecycle. Each
region finishes or aborts, and pending-task cleanup completes, before the next
region begins discovery or history updates.

| Option                         | Default                                       | Behavior                                                                               |
| ------------------------------ | --------------------------------------------- | -------------------------------------------------------------------------------------- |
| `--workers`                    | `MARKET_HISTORY_WORKER_COUNT` (currently 100) | Positive integer; maximum concurrent updates using continuously refilled workers       |
| `--failure-limit`              | `MARKET_HISTORY_FAILURE_LIMIT` (currently 50) | Positive integer; independent failure budget for each region                           |
| `--stale-after-days N`, `-s N` | `6`                                           | Nonnegative integer; only update pairs whose latest response is older than N days; 0 disables the age filter |
| `--progress auto\|live\|plain` | `auto`                                        | Live progress on interactive terminals by default; plain completion messages otherwise |
| `--quiet`                      | Off                                           | Hide routine output and progress, but retain warnings, failures, and abort notices     |

Defaults resolve from the shared runner's constants. Every implemented selection
mode uses a separate failure budget per region, including explicit IDs and market
types. Failed updates, including logged updater exceptions, consume that budget;
cached skips and cancellation do not. At the limit, pending tasks are cancelled
and awaited, and no new pairs for that region start. In-flight updates can
finish during cancellation, so the failure count can exceed the limit. Already
committed writes remain stored; requests already sent cannot be retracted.

Discovery failures and regional aborts do not stop later regions. Any discovery
or history-update failure causes a nonzero exit status after all regions finish.
User interruption stops the whole command after cleanup.

Live progress shows completed/total pairs, elapsed time, updated/skipped/failed
counts, and the latest type ID. The transient display clears on completion, abort,
or interruption. Plain output reports completion at the selected worker-count
interval. Regional and overall summaries reconcile updated, skipped, failed,
cancelled, and not-started pairs; overall totals separately count discovery-failed
regions, whose unknown pair counts are not included. Cancelled/unstarted pairs
are never shown as successfully completed. Explicit single-pair runs also retain
freshness and expiry details.

### Storage and failure details

Unexpired stored responses skip fetching; Argus expiry overrides ESI expiry, and
missing expiry triggers a refresh. Existing ESI caching and rate limiting apply.

Use `--stale-after-days 3` to additionally skip selected region/type pairs whose
latest response `received_at` is no more than three days old. Days are rolling
24-hour periods, not calendar dates; a response exactly N days old is skipped.
The check uses response metadata even for empty histories and counts recent
pairs as skipped in progress and summaries. Pairs without a stored response
are still fetched. Older responses must also pass the existing expiration
check before fetching. The default is six days; `-s 3` is shorthand for
`--stale-after-days 3`. Pass `-s 0` to disable the age filter.
This filter applies to every type-selection mode, independently for each region.

Successful updates store response metadata and daily history transactionally.
Overlapping dates are replaced and older dates remain stored. Empty responses
still record metadata. Failures are reported with a nonzero exit status.
Use `--quiet` to suppress progress and success messages, but not update errors.

All market-history fetch commands include the region and type names and IDs in
history-update failures, using static database records. Unpublished types include
`, Not Published`; published types have no publication label. For example:

```text
Failed: The Forge (10000002), Compressed Arkonor Blueprint (28368), Not Published. Error Message: HTTP 404 Not Found
```

Types absent from the static dataset are labeled `Unknown type` with their ID;
their publication status is unknown and is not labeled. For the single-pair
command, regions absent from static data are labeled `Unknown region` with their
ID. These labels do not change selection, expiry checks, or failure exit statuses.

History database initialization adds a region/type/received-time metadata index
to both new and existing databases without changing stored records. The first
initialization of an existing large database may take longer while the index is
built. Updates use indexed single-row latest-response lookups and exact duplicate
existence checks rather than loading all metadata for each pair.

### Previous history commands

The old commands have been removed. Use the unified command instead; there are no
compatibility aliases or shims.

| Previous command               | Unified replacement                              |
| ------------------------------ | ------------------------------------------------ |
| `market-history-active`        | `market-history --active`                        |
| `market-history-bulk`          | `market-history --market-types --progress plain` |
| `market-history-bulk-progress` | `market-history --market-types --progress live`  |

Pass the same region and filter arguments where supported. Active selection now
also supports filters. The unified command uses independent regional failure
budgets rather than the old bulk commands' global budget, and accepts
`--workers` and `--failure-limit` overrides. The former `--batch-size` option
has been replaced by `--workers` without a compatibility alias. Each worker
starts its next pair as soon as its current update finishes, without waiting
for other workers.

## Market orders

```bash
uv run eve-argus fetch market-orders --region-id 10000002
uv run eve-argus fetch market-orders --hubs
uv run eve-argus fetch market-orders --region-id 10000002 --region-id 10000043 --hubs
uv run eve-argus fetch market-orders --from ./selection.json
uv run eve-argus fetch market-orders --from ./selection.json --legacy-static
```

Provide at least one `--region-id`, a `--from` [selection file](#selection-files),
or `--hubs` to select all configured hub regions. Explicit regions are processed
first, then file regions, then hub regions, with duplicates removed in first-seen
order. File regions must exist in the static map-regions dataset. The active
Argus generation validates them by default; missing Argus data is an error.
Use `--legacy-static` to validate them against Eve-SD instead. This choice only
affects file-region validation. Each selected region's full order book is fetched, not just the
orders within the hub system. Current cached responses
are reused; a failed update stops the command with a nonzero exit status.
Each region reports its stored order count (buy and sell orders combined) for
the fetched or cached snapshot without loading the order records into memory.
`--quiet` suppresses progress messages but not errors.

This command only fetches and stores orders in the dynamic database; it does not
read them back or precompute regional or system-scoped price summaries. The
legacy `fetch hub-orders` command has been removed; use
`fetch market-orders --hubs` to fetch its regional order data.

## Price summaries

```bash
uv run eve-argus reports price-summaries \
  --region-id 10000002 \
  --system-id 30000142 \
  --filter-factor 100 \
  --to ./reports
```

Repeat `--region-id` or `--system-id` to request additional scopes. Supplying
both does not combine them: each region produces a region-wide summary, and each
system produces a separate system summary. A system's region is resolved from
the configured static database, so `--system-id` does not require `--region-id`.
Use `--hubs` to append the configured market-hub system scopes. Repeated and
overlapping scopes are deduplicated.

The command uses each selected region's latest stored order snapshot, calculates
summaries without fetching or saving data, and emits CSV and JSON files. Region
scope filenames use the region name; system scope filenames use the system name.
Both use the sanitized source receipt timestamp. The JSON uses schema version
`3`; for region-scoped reports, `system_id` and `system_name` are null. The filter
factor must be finite and greater than 1; it defaults to `100.00`.

The report includes the `static_release_id`, type and market-group IDs/names, market paths,
independently nullable buy/sell summaries, source metadata, and freshness. Types
with neither side are omitted; a missing side is not a zero price. Prices are
exact decimal strings, not binary floats; absent values are null in JSON and
empty in CSV. Metrics use the existing whole-dataset calculations: `five_price`
is the price threshold reaching 5% of valid volume, including all orders tied at
the cutoff; `average` is volume-weighted. The filter factor and filtered counts
are included in each output.

Argus expiry overrides source expiry; absent expiry means unknown freshness.
Expired snapshots remain exportable with visible warnings. `--quiet` hides
progress, not errors or stale-data warnings. Use `--overwrite` to replace
existing files. Inputs are not modified and no market orders are fetched by the
report command; fetch required orders with `fetch market-orders --region-id`
or `fetch market-orders --hubs`.

## Market history summaries

```bash
uv run eve-argus reports history-summary --region-id 10000002 --period 10 --to ./reports
uv run eve-argus reports history-summary --hubs --start-date 2026-10-25 --period 10 --to ./reports
```

Creates one CSV and JSON report per selected region from locally stored market
history. Repeat `--region-id` to select multiple regions; `--hubs` appends the
regions used by the configured market hubs. Duplicate region IDs are removed.
At least one region or `--hubs` is required. The history database is read-only
and is never refreshed by this command.

`--period` is a positive number of calendar days and defaults to `10`.
`--start-date` is an optional ISO date (`YYYY-MM-DD`) that means the newest day
included in each window, inclusive; the period counts backward from it. For
example, `--start-date 2026-10-25 --period 10` covers October 16 through 25.
Without `--start-date`, each type uses its own latest possible history date,
derived from that type's latest stored history receipt. Consequently, rows in
one region report may have different date bounds.

The JSON uses schema version `2` and contains report metadata (`generated_at`,
`static_release_id`, region ID/name, period, and optional start date) plus records sorted by
`type_id`. Each type row includes its market-group ID/name and market path IDs
and names, actual newest/oldest window dates, missing-day count, volume-weighted
high/average/low prices, average daily order count and volume, and source
receipt/expiry metadata. Market paths follow the same static-data convention as
`price-summaries`. Prices are rounded to two decimal places using currency
rounding and emitted as strings; average daily volume remains a full-precision
decimal string. Unknown values are null in JSON and empty in CSV.

Types with stored history are included even when none of their records falls
inside the selected date window: their missing-day count equals the period,
summary metrics are null, and receipt/expiry metadata comes from their latest
stored history record. Those metadata fields are null only if the region/type
has no stored history at all. Stale history is reported with a warning and is
not refreshed. `--quiet` suppresses progress only; `--overwrite` allows replacing
existing report files.

Output names use the sanitized region name, period, date selector, and report
generation timestamp. For example:

```text
history-summary-The_Forge-10d-latest-2026-11-02T17_18_16_154Z.json
history-summary-The_Forge-10d-latest-2026-11-02T17_18_16_154Z.csv
history-summary-The_Forge-10d-2026-10-25-2026-11-02T17_18_16_154Z.json
```

## Scrapmetal reprocessing reports

```bash
uv run eve-argus fetch market-orders --hubs
uv run eve-argus fetch market-history --hubs --scrapmetal   # optional, slow
uv run eve-argus reports scrapmetal --to ./reports
uv run eve-argus reports scrapmetal --to ./reports --sales-tax 3.6 --broker-fee 1.5
```

Finds items with fixed reprocessing materials that can be bought from sell
orders in each hub system (Jita, Amarr, Dodixie, Hek, Rens) and reprocessed at
that hub for a profit. It also writes per-unit price points for sourcing items
elsewhere. Eligible items are published, listed on the market, outside the Raw,
Gas Cloud, and Reaction material market trees, and have fixed materials. Recovered
quantities are `floor(quantity * yield / 100)` per portion. Inputs are not
modified; nothing is fetched. All formats identify the static release; both JSON
report types use schema version `2`. An eligible item with a missing or invalid
portion size causes an error rather than an unreliable calculation.

Per hub, from the newest regional order snapshot:

```text
scrapmetal-deals-Jita-2026-10-17T22_07_37_553890662Z.md
scrapmetal-deals-Jita-2026-10-17T22_07_37_553890662Z.csv
scrapmetal-deals-Jita-2026-10-17T22_07_37_553890662Z.json
```

Items are bought one portion at a time, cheapest hub sell order first. The walk
stops when the next portion would not be profitable after fees, would fall below
`--min-margin`, or when supply or material buy depth runs out (`limit_reason`).
Each item is evaluated under two material-sale scenarios:

- `sell_to_buy_orders`: materials are sold immediately by walking hub buy orders.
- `list_sell_orders`: materials are listed at the hub 5% sell price, assumed to
  fill in full, with the `--broker-fee` listing cost applied.

Reprocessing tax, sales tax, and listing cost are percentages of gross material
value and are reported as separate ISK columns (default 0). The Markdown report
has one table per scenario, ranked by margin and limited to 100 rows. A row is
ranked when its status is `profitable`, its profit is at least `--min-profit`
(default 100,000 ISK), and its margin is at least `--min-margin` (default 5%).
Rows whose output slippage exceeds `--max-slippage` (default 10%), or whose
material volume exceeds one day of regional history volume, are `thin`. Rows
missing a material price are `incomplete`. CSV and JSON keep every row with its
status and flags. The Markdown report ends with definitions of the `Limited by`
values.

One price-point list is written per run, stamped with the generation time:

```text
scrapmetal-price-points-2026-10-18T12_00_00Z.csv
scrapmetal-price-points-2026-10-18T12_00_00Z.json
```

Each eligible item gets a gross per-unit material value at each hub
(`<hub>_buy`, `<hub>_sell` at hub 5% prices, and `<hub>_hist` at the regional
10-day history average), plus `best_buy_hub` / `best_buy_value`. This is the
break-even bid before fees, hauling, and margin. A value is empty when any
material lacks a price. Per-hub `orders_received_at` and `history_newest_date`
columns identify the sources.

Every hub needs a stored order snapshot; otherwise the command fails before
writing. Market history is optional context (price sanity and liquidity flags)
and never sets a trade price. If the history database is missing, or a hub has
no history, or a hub's history ends more than 7 days before generation, the
command warns and continues. Expired order snapshots are reported, not
refreshed. `--quiet` hides progress, not warnings or errors. Use `--overwrite`
to replace existing files.

Python callers can collect the same structured data without writing files:

```python
from pfmsoft.eve_argus.application.scrapmetal import collect_scrapmetal_reports
from pfmsoft.eve_argus.reports.scrapmetal import ScrapmetalOptions

result = collect_scrapmetal_reports(settings, options=ScrapmetalOptions())
```

The result includes ordered hub deals, cross-hub price points, and a
`history_available` flag. The collector owns its release-pinned snapshot and
optional read-only history connection. It holds the static lifecycle lock
during collection and optional synchronous preflight and progress events.
Callback errors propagate.

## Station trades reports

```bash
uv run eve-argus fetch market-orders --hubs
uv run eve-argus fetch market-history --hubs --market-types   # slow
uv run eve-argus reports station-trades --to ./reports
uv run eve-argus reports station-trades --to ./reports \
  --buy-broker-fee 1.5 --sell-broker-fee 1.5 --sales-tax 3.37 \
  --include 4   # Ships only
```

Finds items to buy with a buy order and relist with a sell order at each hub's
primary station (Jita IV - Moon 4, Amarr VIII, Dodixie IX - Moon 20, Hek VIII -
Moon 12, Rens VI - Moon 8). Inputs are not modified; nothing is fetched.
Three files per station share the stem
`station-trades-<system>-<station_id>-<file_safe_received_at>` (`.md`, `.csv`,
`.json`). Each format identifies the current static release; the JSON uses
schema version `2`.

For each published market type with active orders at the station:

- Proposed prices are one valid tick above the best station buy and below the
  best station sell. Ticks use four significant figures with a 0.01 ISK
  minimum. Only station-anchored buy orders are considered; wider-range buy
  orders may compete but are not modeled.
- Broker fees on both orders and sales tax on the sale are percentages of the
  proposed prices. They default to 0%, which is flagged in every output.
- Regional daily volume is the average over a common 10-day history window that
  ends on the newest stored date before the generation date. Missing days count
  as zero. `--participation-percent` (default 1) sets the assumed share of that
  volume completed per day.
- Rows are ranked by estimated daily net profit, then net margin. Rows with
  missing books, invalid price targets, missing or zero-volume history, or no
  profit are kept unranked in CSV and JSON and counted in Markdown. Markdown
  shows the top 100 ranked rows.

`--include` and `--exclude` take market-group IDs and may be repeated. They use
the same subtree rules as `fetch market-history`: an empty include means all,
exclusions always win, and unknown groups are a usage error. Filtered types are
dropped from every output, and the filters and the filtered-out count are
recorded in each report.

Every hub needs a stored order snapshot; otherwise the command fails before
writing. A missing history database warns and leaves every row unranked.
Expired order snapshots are reported, not refreshed. `--quiet` hides progress,
not warnings or errors. Use `--overwrite` to replace existing files.

Python callers can collect structured reports without writing files:

```python
from pfmsoft.eve_argus.application.station_trades import collect_station_trade_reports
from pfmsoft.eve_argus.reports.station_trades import StationTradesOptions

result = collect_station_trade_reports(settings, options=StationTradesOptions())
```

The result contains ordered reports and a `history_available` flag. The
collector owns its release-pinned snapshot and optional read-only history
connection, and holds the static lifecycle lock during collection. Optional
synchronous events support preflight and progress; callback errors propagate.

## Hub-to-hub trades reports

```bash
uv run eve-argus fetch market-orders --hubs
uv run eve-argus reports hub-trades --to ./reports
uv run eve-argus reports hub-trades --to ./reports \
  --sales-tax 3.37 --transport-per-m3 800 --min-profit 1000000 \
  --exclude 4   # No ships
```

Finds items to buy from sell orders at one hub's primary station, haul, and sell
immediately into buy orders at another hub's primary station. Each hub is a
source in turn, and the other four are its destinations. Inputs are not
modified; nothing is fetched. Three files per source share the stem
`hub-trades-from-<system>-<station_id>-<file_safe_generated_at>` (`.md`,
`.csv`, `.json`). Each format identifies the current static release; the JSON
uses schema version `2`.

For each published market type with station sells at the source and station
buys at a destination:

- Both books are walked: the cheapest source sells fill the highest destination
  buys while each unit's `buy × (1 − sales tax) − sell − transport per unit`
  is positive. Buy orders whose minimum volume cannot be met are skipped and
  flagged. The row records why the walk stopped (`profit_exhausted`,
  `source_supply`, or `destination_demand`).
- Volume is packaged m³ when available, otherwise m³. Transport cost is total
  m³ times `--transport-per-m3`. Sales tax and transport default to 0, and each
  zero is flagged. Broker fees do not apply.
- Rows are ranked by total net profit, then profit per m³. Rows at or below
  `--min-profit` and rows with unknown m³ (when transport is above 0) are kept
  unranked in CSV and JSON. Routes with no profitable unit are only counted.
  Markdown shows the top 100 ranked rows.
- When an item is profitable to several destinations, every row records the
  match count, the best destination (highest net profit), and the alternates.
  Markdown marks the best row with ★ and lists these items in their own
  section. Each destination's walk uses the same source supply, so
  per-destination profits are alternatives. Summary totals count only best
  matches.

`--include` and `--exclude` follow the same market-group subtree rules as
`station-trades`. Every hub needs a stored order snapshot; otherwise the command
fails before writing. Expired snapshots, and snapshots received more than 30
minutes apart, are flagged rather than refreshed. Only primary-station orders
are matched. `--quiet` hides progress, not warnings or errors. Use
`--overwrite` to replace existing files.

Python callers can collect the same structured reports without writing files:

```python
from pfmsoft.eve_argus.application.hub_trades import collect_hub_trade_reports
from pfmsoft.eve_argus.reports.hub_trades import HubTradesOptions

reports = collect_hub_trade_reports(settings, options=HubTradesOptions())
```

The collector requires stored orders for every hub and returns one report per
source. It owns its release-pinned snapshot and releases the dynamic database's
static lifecycle lock before matching trades. Optional synchronous events
provide source preflight and progress; preparation and reading events run
while the lock is held.

## Corporation blueprints report

```bash
uv run eve-argus reports corporation-blueprints --corporation-id 98196252 --to ./reports
```

Uses the latest stored blueprint snapshot for the explicit or configured
corporation, without refreshing inventory. Populate it separately with
`uv run eve-argus fetch corporation-blueprints`. Types and derived market
groups must exist for the current local static release.

Four files share the stem
`corporation-blueprints-<corporation_id>-<file_safe_received_at>`:

- `.json`: source metadata, static release ID, all enriched inventory, original
  summaries, missing BPOs, and name-resolution diagnostics.
- `.md`: freshness, owned-original summaries and missing BPOs by market path,
  plus separate detailed originals/stacks and copies tables.
- `-owned.csv`: one row per original/stack/copy source record, including raw
  quantity/runs sentinels, names, location flags, and metadata.
- `-missing-bpo.csv`: one row per missing published market-blueprint type with
  nullable static base price (not a live market quote).

All originals, including unpublished/nonmarket types, appear in inventory and
original summaries. Missing originals are compared only against published types
beneath blueprint market group 2. Copies alone do not satisfy BPO ownership.
Quantity `-1` is one original, `-2` one copy, and positive quantities count stacked
originals; other values are errors. Copy runs are not item counts. Summary ME/TE
comes from one actual original, selected by highest ME, TE, raw quantity, then
smallest item ID.

All formats identify the static release used. CSV columns are fixed, optional
values use empty cells, paths use `/`, and empty views retain headers. JSON
preserves nulls and raw fields. An empty snapshot has
no inventory but still lists all eligible missing originals. Missing snapshots
are errors; expired snapshots remain usable with stale-data notices.
An incompatible static schema or a derived cache from another release stops the
report before name lookup or file writes; repair the static data or roll back.

Only corporation and station-range location IDs are sent to public name lookup.
Private/container locations remain `UNKNOWN`, with IDs and flags preserved.
Name-resolution warnings are omitted from CLI/Markdown but retained in JSON/logs;
actual lookup failures are errors.

The directory is created as needed. Source receipt time is sanitized with the
existing filename helper; generation time does not affect filenames. Use
`--overwrite` when regenerating a snapshot and `--quiet` to suppress progress,
not errors or stale-data warnings. All formats render before writes begin;
filesystem errors may still leave partial output and return a nonzero exit status.

Python callers can prepare the snapshot before acquiring a link, then collect
the report with their own `EveLink`:

```python
from pfmsoft.eve_argus.application.corporation_blueprints import (
    collect_prepared_corporation_blueprints,
    prepare_corporation_blueprints,
)

prepared = prepare_corporation_blueprints(settings, corporation_id=98196252)
report = await collect_prepared_corporation_blueprints(prepared, esi_link=link)
```

Preparation owns and releases its static snapshot; an optional `on_selected`
callback allows preflight before inventory is read. Name lookup uses the
caller-owned link after the static lifecycle lock is released.
By default, `prepared.market_groups` contains native `MarketGroupPath` values.
With `argus_static=False`, it contains legacy derived-group values.

## Industry production report

```bash
uv run eve-argus reports industry \
  --system-id 30000142 --corporation-id 98196252 --owned --to ./reports
```

Estimate BPC-based production and sale outcomes using stored snapshots, without
fetching or network name lookups. `--system-id` is required and may identify any
known solar system. The report assumes an NPC station, Omega and relevant skills
at level 5; **the user must verify that the station services are available**.
The corporation ID can be omitted when configured.

Choose one selection: `--owned` for supported owned BPO products and their
invention results; `--not-owned` for eligible missing BPOs and their invention
results with hypothetical access; `--sample` for up to four representative owned
routes (the default); or repeat `--type-id` for exact product IDs. For hypothetical
BPOs only, `--me` and `--te` default to 10 and 20. The unowned eligibility
heuristic is not proof that a BPO can be purchased; its purchase and research costs
are excluded. The industry report skips unpublished blueprint recipes entirely,
including their manufacturing, invention, and reaction activities.

Initialize static data with `eve-argus static create --download` (or
`eve-argus static create --from <sde-directory>`) and
populate snapshots separately using `fetch corporation-blueprints`, `fetch
markets-prices`, `fetch industry-systems`, `fetch market-orders --hubs`, and
`fetch market-history --hubs --industry-types`. A missing required snapshot fails;
missing individual prices, blueprints or histories remain explicitly unavailable.
Sources are selected independently, stale data warns without refreshing, and the
report records their provenance. History uses ten calendar days ending at each
region/type's latest completed stored date; missing days are shown and volume is
divided by ten. History is stale when its receipt is older than `--history-stale`
days (default 7), irrespective of expiry. Regional history is not hub-local.

Python callers can collect the structured report without writing files:

```python
from pfmsoft.eve_argus.application.industry import (
    IndustryOptions,
    collect_industry_report,
)

report = collect_industry_report(
    settings,
    corporation_id=98196252,
    system_id=30000142,
    options=IndustryOptions(selection="owned"),
)
```

Option rates and the build cutoff are fractions, not percentages. The report
includes its inputs, source metadata, warnings, and plans. Input collection owns
and closes the release-pinned snapshot before calculation; optional synchronous
events report reading and calculation progress.

The fixed strategies buy all direct inputs or manufacture supported subassemblies.
The third strategy, `buy-build-inputs`, mixes purchased and manufactured inputs.
Make-all and mixed strategies are omitted when there are no expandable inputs.
Inputs are valued at Jita primary-station
sell 5%; reaction products are purchased. Copying, invention and manufacturing
fees are included, using the selected system's indices. Estimates exclude existing
inventory, BPO acquisition/research, decryptors and scheduling. Invention
costs use rounded-up expected attempts, not a success guarantee. `--sales-tax`
defaults to 3.6% and `--broker-fee` to 1%; sales tax applies to all sale bases,
and broker fees to sell and history scenarios. Prices and depth are indicative,
not execution guarantees.

`--build-cutoff` accepts 0-100 percent and defaults to **8%** for the mixed
strategy. The final product is always manufactured. At the default cutoff, each
built input's whole-batch cost must be at most 92% of buying its aggregated
required quantity at Jita sell 5%, using unrounded Decimal
costs. Both alternatives include inbound transportation; building also includes
copying, invention, installation fees, and required external consumables. Final
output transportation is common to all choices and is excluded from this comparison.

The planner evaluates nested buy/build combinations, combining shared-component
demand before rounding batches and giving no credit for surplus. It selects the
lowest-cost combination satisfying the cutoff for every built input. Independent
branches are searched separately; large connected groups of shared manufacturing
inputs can still require an exponential number of combinations. Equal-cost
combinations prefer fewer builds, with type IDs providing deterministic ordering.
When only one alternative has a complete estimate, it is used with an explanation;
if neither is usable the estimate stays incomplete. Reaction outputs are always
purchased. HTML and optional Markdown include an **Input sourcing decisions** table;
CSV includes a third strategy row and `build_cutoff_pct`.

### Optional PI factory supply

Add `--build-pi` to consider Planetary Interaction factory production:

```bash
uv run eve-argus reports industry \
  --system-id 30000142 --owned --build-pi --to ./reports
```

`--pi-p1-p2-tax` and `--pi-p2-p4-tax` accept **percentages from 0 to 100** and
both default to **6%**. These are effective customs rates, including applicable
owner/NPC charges and skill effects, not percentages of market value. Import
uses the material's fixed taxable base times the rate divided by two; export
uses its base times the rate.

The producing profile purchases P1 at Jita sell 5%, imports it, and makes/exports
P2. The upper-tier profile imports purchased or self-produced P2 and any direct
P1 ingredients, makes P3 locally for P4, and exports the supplied P3/P4. Local P3
does not incur export/reimport charges. P3 can also be supplied directly to
industry. No P0 extraction, existing inventory, factory setup, capacity, or
production schedule is modeled. PI has no blueprint, ME/TE, or NPC installation
charges. Recipes, volumes, and customs bases come from the packaged reviewed PI
reference transcription, not live SDE schematic data.

Buy-all remains the purchased-input baseline. Make-all uses supported PI
production; mixed sourcing applies `--build-cutoff` to **steady-state delivered
unit costs**, including applicable customs and attributed external inbound
transport. Internal PI transportation is excluded. Shared linear PI estimates
are cached rather than added to the manufacturing combination search.

Two accounting views are deliberately separate:

- **Profitability:** consumed PI units times the steady-state production cost.
  Inbound transport uses their attributed external Jita input value, not the
  complete procurement bill. Customs are already included in PI production cost.
- **PI External Shopping List:** a separate illustration for each product/strategy,
  aggregating its selected PI routes before rounding to whole recipe cycles.
  It shows whole purchases, customs, external inbound outlay, and production
  leftovers. Surplus stays local when the profile has local demand; otherwise
  it is exported as stock for other operations. This outlay is **not added to
  profitability**, and alternative lists must not be summed.

For example, a P2 recipe producing five units from 40 units of each of two P1
inputs requires two cycles for seven P2: buy 80 of each P1, produce ten P2, and
retain three. The industry estimate still charges only seven steady-state units.

HTML and optional Markdown include PI sourcing, the separate shopping list, and
production/leftover tables. When enabled, `industry-report.csv` adds the factory
rates and allocated PI cost/customs/external-input value.
`pi-procurement.csv` separately exports `purchase`, `production`, and `summary`
rows, including profile, cycles, quantities, stock boundary, taxes, and outlay.
Missing prices retain known quantities and customs, but leave dependent totals
unavailable; mixed sourcing uses a priced alternative when available.

Without `--build-pi`, calculations, input-price lookup scope, and output schemas
remain unchanged. Required PI input prices are read from the same stored Jita
order snapshot; nothing is fetched or refreshed.

### Transportation and output

`--transportation` estimates value-based transportation in both directions. Its
default is `0.033` (3.3% **per leg**, not 0.033%):

- Inbound: external shopping-list quantities × Jita sell-5% prices × factor,
  including copying and invention consumables. Internal manufactured transfers
  and installation fees are not included in the transported value. With PI
  enabled, add the external Jita input value attributed to consumed steady-state
  PI units, not its whole-cycle procurement purchases.
- Outbound: full produced final-product quantity × Jita regional historical
  average × factor. Other hubs' history and spot buy/sell prices do not affect
  this estimate; component surplus is not transported separately.

Both legs apply to every hub and sale basis. Profit subtracts production and
transportation costs; return divides profit by their combined cost. Production
cost remains separately available. Missing Jita history leaves outbound
transportation, transport-inclusive totals, profit, and return unavailable, with
a warning rather than a spot-price fallback. `--transportation 0` disables both
legs without requiring history. These are estimates, not hauling quotes.

CSV adds `transportation_factor`, `input_transport_cost`, `output_transport_cost`,
`transportation_cost`, `allocated_cost_with_transport`, and
`unit_cost_with_transport`; `allocated_cost` and `unit_cost` remain production-only.
HTML and optional Markdown show transport-inclusive summary costs and both legs
in each strategy's cost reconciliation. Sales Data, group sales summaries, and
Profit Opportunities tables show inbound, outbound, and total transportation
costs per batch beside sales tax and broker fees. These are repeated scenario
comparisons, not additional transportation charges. CSV unknowns remain empty
cells.

Each run creates an `industry-<corporation>-<system>-<generated timestamp>`
directory under `--to`, with `industry-report.csv` and linked `html/` pages.
Open the HTML index; the Profit Opportunities pages show
sell 5% price scenarios with at least 20% unrounded return **and regional average
daily traded units strictly greater than the produced batch quantity**. Missing
sales volume does not qualify. Opportunity tables include the product group
immediately after the product name, and Profit/unit, Profit/batch, Profit in
market/day ISK, and Return % immediately after average traded units/day.
**Profit in market/day ISK** is unrounded profit/unit multiplied by average
regional traded units/day: the potential daily profit from supplying the entire
day's demand at the stored sell 5% price, after sale fees and both
transport legs. It does not account for production capacity or price impact and
is not a guaranteed hub-local sales forecast.
Opportunity profits, returns, ranking, and sale fees use sell 5% prices; missing
sell prices do not fall back to history. Outbound transportation still uses Jita
historical-average valuation. Status warns when sell 5% is below the historical
average or **strictly more than 20% above it**, comparing unrounded prices.
Each hub has separate **No invention required**
and **Invention required** tables, determined by the final product's blueprint
route; invention for intermediate inputs does not change its grouping. Table labels
are direct links, with per-table links under each hub in the HTML sidebar and
Markdown navigation. CSV retains full
calculation precision; detail displays two decimals. Each detailed product-group
page starts with a Sales Data Summary containing only Jita `sell_5pct` outcomes
for its products and strategies, linked to their detail sections. The full
per-strategy sales tables still include every hub and sale basis. `--quiet` hides
progress, not warnings or errors. Products are sorted alphabetically
(case-insensitive, with type IDs breaking ties) in detail pages, their sidebars,
sales summaries, and index tables. Index table headings link to the corresponding
product-group detail page. `--overwrite` permits replacing colliding files, but
does not remove obsolete files. All files render before writing; filesystem
failures may leave partial output.

Numeric columns in industry HTML and Markdown tables are right-aligned, including
their headers. Displayed integers and decimals use comma grouping (including 5%
depth); integer counts retain whole-number formatting, and decimals retain two
decimal places. Raw sort keys and CSV values are unchanged.

All industry HTML tables support sorting by clicking a column header: first click
ascending, next click descending. Each table sorts independently, using unrounded
numeric values and case-insensitive text comparisons; unavailable or empty cells
remain last in both directions. An arrow indicates the active sort direction.
Initial report ordering is unchanged until a header is clicked. Sorting is
embedded in each HTML file, works offline with `file://`, and requires no external
scripts or server. Markdown and CSV ordering are unaffected.

Markdown is opt-in: add `--markdown` to also generate linked `markdown/` pages.
Markdown tables still use the shared formatter, which can add substantial time
for large owned-BPO reports. Without the flag, no Markdown pages are rendered,
formatted, or written; existing Markdown artifacts are left untouched.

INFO-level timing logs record input loading (`industry.read_inputs`), production
calculations (`industry.build_report`), presentation (`industry.presentation`),
CSV/HTML rendering (`industry.csv`, `industry.html`), optional Markdown rendering
(`industry.markdown`), and file writing (`industry.write`). `--quiet` suppresses
console progress, not logging, warnings, or errors.

## Corporation industry jobs report

Generate JSON, CSV, and Markdown from a corporation's latest stored jobs snapshot:

```bash
uv run eve-argus reports corporation-jobs --corporation-id 98196252 --to ./reports
```

Omit `--corporation-id` to use the configured corporation. The report command does
not refresh jobs; populate the dynamic database separately with
`uv run eve-argus fetch corporation-jobs`. A missing snapshot is an error; an empty
snapshot produces a valid report. Expired snapshots are reported with a warning.
Static types, derived market groups, and industry activities must already be
available for the current local static release. An incompatible schema or a
derived cache from another release stops the report before name lookup or file
writes; repair the static data or roll back.
Public name lookups require ESI access; private location names remain `UNKNOWN`,
with their IDs preserved. Lookup errors are reported rather than hidden.
Name-resolution diagnostics remain in JSON and application logs, but are not
printed by the CLI or included as warnings in Markdown.

Python callers can prepare a snapshot, then enrich it with a caller-owned link:

```python
from pfmsoft.eve_argus.application.corporation_jobs import (
    collect_prepared_corporation_jobs,
    prepare_corporation_jobs,
)

prepared = prepare_corporation_jobs(settings, corporation_id=98196252)
report = await collect_prepared_corporation_jobs(prepared, esi_link=link)
```

The optional `on_selected` callback allows preflight before jobs are read.
Preparation releases its static snapshot before name lookup begins.
By default, `prepared.market_groups` contains native `MarketGroupPath` values.
With `argus_static=False`, it contains legacy derived-group values.

The destination directory is created when necessary. All three files use the stem
`corporation-jobs-<corporation_id>-<file_safe_received_at>`, where `received_at` is
the source snapshot's timestamp, not report generation time. For example:

```text
corporation-jobs-98196252-2026-10-17T22_07_37_553890662Z.json
corporation-jobs-98196252-2026-10-17T22_07_37_553890662Z.csv
corporation-jobs-98196252-2026-10-17T22_07_37_553890662Z.md
```

Use `--overwrite` to replace files from an earlier run of the same snapshot.
`--quiet` suppresses progress, but errors and warnings remain visible. All formats
are rendered before writing; filesystem errors can still leave partial output and
are reported with a nonzero exit status.

All formats identify the static release used. JSON includes source metadata and
enriched jobs, with costs encoded as decimal
strings and absent values as null. CSV repeats metadata per job, uses empty cells
for absent values, slash-separated market paths, and headers only for empty
snapshots. Markdown includes source freshness, character summaries, and status
tables with job IDs, products, runs, and blueprint market paths.

Summary T/A/R/P counts mean current Total / Active / Ready / Paused; total excludes
historical and unrecognized statuses. Research aggregates copying, invention, ME,
and TE. An active job ending at or before report generation time is effectively
ready. Original statuses remain available in every format.
