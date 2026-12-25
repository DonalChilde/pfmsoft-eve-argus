# Eve Argus static-data package

## Status

**Active implementation plan.**

This prompt defines the first implementation slice from the architecture work
in
[`application-architecture.md`](application-architecture.md).

This plan does not implement Eve-SD, Eve Link, market history, market orders,
character data or corporation data.

## Purpose

Create an Eve-Argus static-data package that owns imported static data and
returns Eve-Argus models to every consumer.

The package must:

- import supported data from Eve-SD releases;
- validate and convert source records;
- store one Eve-Argus database for each imported release;
- retain verified older release databases;
- publish one active release;
- derive known static relationships during import;
- expose localized values through Eve-Argus models;
- prevent consumers from depending on Eve-SD database internals.

## Decision

Eve-SD remains the source and release provider.

Eve Argus owns the static database and the consumer contract.

Normal Eve-Argus reads must use the Eve-Argus static database.
They must not open or query the Eve-SD database directly.

Eve-SD may remain available to the static lifecycle implementation for:

- download;
- local release discovery;
- sync;
- rollback;
- re-import;
- source verification.

The static package must not expose Eve-SD objects to other packages.

## Package boundary

Use the existing `pfmsoft.eve_argus.static` package as the implementation
boundary.

Keep the package responsible for:

- static lifecycle operations;
- Eve-SD import;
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

## Database layout

Add an Eve-Argus static database location to
[`EveArgusSettings`](/home/chad/Projects/pfmsoft-eve-argus/src/pfmsoft/eve_argus/settings.py).

A static database layout should support:

- one database per imported Eve-SD release;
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

## Release lifecycle

The static import lifecycle must be:

1. Eve-SD downloads or identifies a source release.
2. Argus selects its supported datasets.
3. Argus reads source release metadata.
4. Argus creates a staged Eve-Argus database.
5. Argus converts supported Eve-SD records to Eve-Argus models.
6. Argus validates complete records and required relationships.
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
- do not fall back to Eve-SD typed reads;
- do not publish old Eve-Argus models as a silent compatibility shim;
- tell the user to update Eve Argus and Eve-SD to compatible releases.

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

Do not import the full Eve-SD database as an undifferentiated copy.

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

Generated Eve-SD models may remain the source conversion format.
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
fallback. Both strings were resolved during import. Store all source
translations, including those not selected for this result. Document how
optional source fields and any distinction between absent and null values are
preserved.

Market paths and published type IDs are derived relationships, not fields in
the source `marketGroups` record. Expose them separately through the static
snapshot API.

## Localization

Define an application-wide language in Argus `config.toml` and include it in
the resolved settings snapshot. The packaged default is English (`"en"`).
Reuse the existing `Language` literal where appropriate. Validate configured
and requested values; reject unknown codes explicitly.

Static query operations accept `language: Language | None = None`.
An explicit language overrides the application setting for that query;
`None` uses the setting captured when the snapshot opens. Querying in a
different supported language must not require another import.

During import, preserve all available source translations and prepare a
resolved value for each supported language, using this order:

1. The requested translation.
2. The English translation.
3. The literal string `"Undefined"`.

Log fallback use and missing translations during import and validation, with
enough dataset, release and language context for diagnosis. Avoid excessive
per-record logging; summaries can include counts and representative examples.
Queries return the prepared database value as `str`; they do not choose a
fallback or log missing translations. Return optional source fields according
to their documented absence semantics rather than treating an absent field as
an empty string.

This fallback does not authorize accepting malformed records or incompatible
schemas. Report source validation failures explicitly, including when a
generated source converter requires a field that is missing.

Resolve localized market-path names with the same import-time policy. Store
the results for all supported languages, not only the language configured
during import. Do not localize at report or calculation call sites.

Pass the application language to Eve-Link requests where the endpoint and
installed API support it. Verify the endpoint contract and language-aware cache
identity; do not assume every endpoint accepts a language parameter.

## Schema compatibility

For each supported dataset, compare:

- Eve-SD source schema;
- generated Eve-SD converter;
- complete Eve-Argus record model;
- Eve-Argus database schema;
- model version;
- derivation version.

Use a result model that reports:

- compatible;
- changed;
- unsupported;
- missing;
- invalid;
- validation error.

Schema changes must require an explicit Eve-Argus model or database migration.
Do not silently:

- drop unknown fields;
- convert unsupported values;
- fall back to generated Eve-SD records;
- activate an unverified release;
- return untyped dictionaries.

If Eve-SD changes a supported schema:

1. detect the incompatible change;
2. stop import;
3. report the dataset and source release;
4. tell the user to update Eve Argus or its supported SDE model package;
5. retain the active Eve-Argus release.

## Static-derived data

Calculate known relationships during static-dataset import.

The first required derived values are:

- complete market-group paths;
- direct and effective published type IDs;
- the published type set;
- any existing relationships already calculated for reports.

Store derived values in the Eve-Argus static database.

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

Define a narrow API, for example:

- `open_static_snapshot(settings)`;
- `record(dataset, record_id, language=None)`;
- `records(dataset, language=None)`;
- `market_group(group_id)`;
- `market_groups()`;
- `published_type_ids()`;
- `resolve_type_market_path(type_id)`;
- `schema_compatibility(release)`.

Names and exact types may change during implementation.
The final API must remain small and complete.

The snapshot must not expose SQLite connections or Eve-SD database objects.

## Lifecycle API

Move static lifecycle behavior behind the Eve-Argus static package.

Define explicit operations for:

- initialize;
- create;
- sync;
- list releases;
- rollback;
- reset;
- validate;
- derive;
- publish;
- inspect active state.

Keep CLI progress, terminal output and exit status in the CLI.

Keep Eve-SD source selection in a caller-supplied source factory or adapter.
The static package should accept that source without importing CLI internals.

## Resource ownership

Define who opens and closes each resource.

The implementation must explicitly cover:

- Eve-SD source database or source release;
- staged Eve-Argus static database;
- active Eve-Argus static database;
- snapshot connection;
- lifecycle lock;
- cache handle;
- concurrent readers;
- partial publication;
- process shutdown.

Use explicit context managers for entered resources.

Do not use process-global database connections.
Do not assume one long-lived connection across CLI processes.

## Migration from current code

The current static implementation reads generated Eve-SD records directly.
It also stores derived market-group identity in the Argus dynamic database.

The implementation must replace these relationships in bounded phases:

1. add the Eve-Argus static database path and lifecycle;
2. add Eve-Argus static record models;
3. add one import vertical slice;
4. add typed static snapshot reads;
5. add localization;
6. move market-groups and published type IDs into the static database;
7. update direct callers;
8. remove direct Eve-SD reads from Eve-Argus capabilities;
9. remove superseded dynamic-state ownership.

Do not retain Eve-SD compatibility shims as permanent behavior.

## Caller migration

Current callers include:

- market-history selection;
- region and system selection;
- price summaries;
- hub and station trades;
- scrapmetal;
- industry inputs;
- corporation reports;
- export commands;
- planetary interaction.

Update these callers to use the static snapshot API.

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
- source database mismatch;
- schema incompatibility;
- record validation failure;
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

Mock Eve-SD download and source dependencies.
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
- invalid source record;
- incompatible schema;
- unknown Eve-SD fields;
- missing source fields;
- requested language found;
- requested translation missing with English available;
- requested and English translations missing, yielding `"Undefined"`;
- fallback logging during import and no fallback work during queries;
- English as the default when no application language is configured;
- application default and per-query override, including a change after import;
- unknown language;
- complete market-group path;
- published type membership;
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
- concurrent snapshot readers;
- snapshot lifetime and cleanup.

Compare Eve-Argus static database records against the corresponding Eve-SD
source records and the Eve-Argus model contract.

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

### Phase 1: model and database contract

- Define Eve-Argus static record models.
- Define source metadata models.
- Define active-release metadata.
- Define database schema and migrations.
- Define the application language setting and import-time fallback behavior.
- Add the static database setting.

**Exit criterion:** the package can create a typed Eve-Argus static database
schema and validate sample records.

### Phase 2: import vertical slice

- Implement staged release import.
- Import a small supported dataset set.
- Convert generated Eve-SD records to Eve-Argus models.
- Validate the complete records.
- Add atomic publication.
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
- Store direct published type membership.
- Store effective published type indexes.
- Derive and publish them inside the staged import lifecycle.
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

- Eve-SD data imports into Eve-Argus static databases.
- Each imported release has a retained, typed database.
- One release is active and release-pinned snapshots cannot mix releases.
- Database queries return Eve-Argus models.
- The public static API does not expose Eve-SD database internals.
- Complete records are stored and validated.
- Schema changes are detected before publication.
- Localized values support requested-language lookup and documented fallback.
- Known static relationships are derived during import.
- Market paths and published type IDs are available from the static package.
- Caches remain optimization only.
- Failed import leaves the active release unchanged.
- Rollback activates a verified retained release.
- Static lifecycle and snapshot operations have focused tests.
- Maintained Eve-Argus callers use the static package boundary.
- CLI behavior and presentation remain at the CLI edge.
