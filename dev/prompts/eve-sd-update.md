# Update EVE static data integration for eve-sd 0.6.0

## Goal

Restore Argus functionality with `pfmsoft-eve-sd` 0.6.0 and move static data
management to the release-based SDE service. This is a breaking update: legacy
static database formats, build-based configuration, old APIs, and CLI
compatibility do not need to be supported. Preserve useful report, fetch, and
export semantics where they remain appropriate, not legacy implementation.
Make breaking changes where useful rather than adding compatibility shims.

## Agreed scope

- Use one Argus static database, `eve-static-db.sqlite`, in the application
  directory alongside the other application databases. Use eve-sd's
  `SdeDatabase` as the source of truth; do not require a separate persistent
  Argus static database or a per-release store.
- Argus operates on the database's current release only. It does not expose
  per-operation historical release selection or retention. Current means
  current locally, not necessarily the latest remote release until the
  database is synced. Argus can use eve-sd to roll back to a locally retained
  release, making it current for subsequent Argus operations.
- Provide `eve-argus static rollback` when a newer release has an incompatible
  schema, so Argus can use an older retained release until its models are
  updated.
- The `eve-argus static` group provides a limited workflow for initializing
  this database, downloading and importing an initial dataset, syncing, and
  resetting it, listing releases, and rolling back to a retained release.
  Match eve-sd's command names, options, defaults, and output conventions where
  applicable, except that no `--db` option is needed: all commands target the
  configured Argus database. Initial population can use the sync API if that
  satisfies the download-and-import workflow.
- Reset accepts either `--from` with a complete local release directory or
  `--download` to fetch the latest release. It creates a fresh database,
  populates it from the selected source, and replaces the current Argus
  database only after creation and population succeed.
- Resolve the current release once per Argus operation and use it for all
  reads, even if another process syncs during that operation.
- Prefer direct access to validated, schema-generated SDE records over
  duplicating the SDE in Argus models and tables. Keep only the derived
  structures and domain logic Argus needs, such as market-group paths and
  published type membership. Update consumers to use SDE field names rather
  than adding a broad Python-style naming compatibility layer.
- Keep the complete set of generated SDE models and converters, including
  datasets Argus does not use, so updates can copy the generated package and
  run tests. Place the msgspec package at
  `src/pfmsoft/eve_argus/esd/eve_sde_msgspec`. Document the eventual
  model-update workflow; updating Argus's schema definitions and generated
  models requires a new Argus point release.
- Prefer storing rebuildable derived data in the existing Argus dynamic
  database, linked to the source release and regenerated when the current
  release changes. The Argus code that creates or changes the current release
  triggers the initial build or rebuild, including after sync, reset, and
  rollback. A release change is the only staleness trigger; resetting to the
  same release does not make derived data stale. Confirm this design against
  consistency and performance requirements; it must not replace or remove
  unrelated dynamic data.
- Document that only Argus code may modify the Argus SDE database. Using the
  embedded or standalone eve-sd CLI to download release files remains allowed,
  but direct mutations of the Argus database are unsupported.
- Replace the old Argus static database store and manifest with the single
  eve-sd database. Leave any legacy files untouched until deliberately removed.

### Static command language

Follow eve-sd 0.6.0's `db` commands for the agreed operations:

- `eve-argus static init [--tenant TENANT]`: initialize an empty database.
- `eve-argus static create --download` or `--from RELEASE_DIRECTORY`:
  create and seed a database; allow eve-sd's `--tenant` option.
- `eve-argus static sync [--from RELEASE_DIRECTORY]`: sync remote latest or a
  complete local release.
- `eve-argus static releases`: list retained local releases, newest first,
  identifying the current release.
- `eve-argus static rollback --release RELEASE_ID`: activate an earlier
  retained release.
- `eve-argus static reset --from RELEASE_DIRECTORY` or `--download`: replace
  the database using the selected source. Require exactly one source, as with
  eve-sd's `create`. Reset is an Argus-specific operation.

Where eve-sd offers output options such as `--indent`, preserve them for
corresponding commands. Release-changing operations also manage derived data;
do not expose the rest of eve-sd's database commands merely to mirror its CLI.

References:

- [Official static data documentation](https://developers.eveonline.com/docs/services/static-data/)
- [SDE over HTTP announcement](https://developers.eveonline.com/blog/the-sde-over-http-static-data-dynamically)
- [eve-sd 0.6.0 documentation](https://github.com/DonalChilde/pfmsoft-eve-sd/blob/v0.6.0/README.md)
- [eve-sd 0.6.0 release](https://github.com/DonalChilde/pfmsoft-eve-sd/releases/tag/v0.6.0)

Use the versioned eve-sd README for current usage and API details; its
changelog is not a useful source for this migration.

For development, a populated database is available at
[`dev/tmp/sde-db-new/sde.sqlite`](../tmp/sde-db-new/sde.sqlite). A read-only
inspection found format 2, tenant `tranquility`, and current release
`20261207T110646Z`; these are observations, not fixed test expectations. Use it
to inspect schemas, records, and representative performance. Do not modify the
provided database; use a temporary copy for any mutation experiments.
Generated msgspec models and converters for that release, plus an exercise
report, are available under [`dev/tmp/sde-models/`](../tmp/sde-models/). Use
them as reference material when evaluating generated models; do not assume the
generated schema remains valid for later releases.

## Current state and constraints

- `pyproject.toml` requires eve-sd >=0.5.0 and `uv.lock` resolves 0.5.0. Argus still
  imports `EveSdDbQueryManager` and `SdeMetadata` from the old API; with 0.5.0
  installed, even `eve-argus --help` fails on import. The dependency declaration
  and lockfile still need to be updated and validated against 0.6.0.
- Argus currently imports 11 datasets into its own relational database, uses a
  manifest and one database per build, and selects the configured build or the
  highest build number. The new SDE uses release IDs for identity: multiple
  releases can share a build number. Build numbers remain metadata, not unique
  release identifiers.
- The Argus database is not just a copy: it localizes fields to English by
  default, computes market-group paths and published type membership, and
  applies blueprint filtering and integrity checks. Reports, fetch selection,
  exports, and tests depend on its typed records and read functions.
- eve-sd's `SdeDatabase` stores multiple releases for one tenant, reuses
  unchanged dataset content, and supports sync, offline import, freshness,
  historical queries, rollback, and retention. Its format 2 databases must be
  rebuilt from the SDE rather than upgraded from earlier eve-sd formats.
  Upstream normally retains only the current and previous releases. Rollback
  requires the target release to have been retained locally.
- In 0.6.0, `SdeDatabase.init` creates an empty database; seeded
  `SdeDatabase.create` takes a local directory or client as `source`. An
  existing database's `sync` accepts either source, including for offline
  initial population. Seeded creation requires hard-link support on the
  destination filesystem. Verify the exact API and filesystem behavior when
  implementing reset.
- Version 0.6.0 also adds a separate file-store backend for streaming reads.
  It does not replace the agreed single SQLite database design.
- eve-sd checks manifest, key, and indexing requirements, but does not perform
  full JSON Schema validation. `TypedDict` annotations would not add runtime
  validation. Records include unpublished data unless explicitly filtered.
- eve-sd can generate schema-based TypedDicts, dataclasses, or msgspec models
  and dataset converters. TypedDict conversion is a cast; dataclass conversion
  checks structure and enums but generally not scalar values; msgspec
  conversion validates generated types but is not full JSON Schema
  validation. Dataclass and msgspec converters reject unknown fields, so schema
  changes may require model regeneration. Query methods accept converters.
- The eve-sd CLI is already mounted under `eve-argus util eve-sd`; Argus also
  has its own `static import-db` command.

## Decisions to make before implementation

1. **Access and derived data:** Design a thin access layer and determine which
   derived data warrants storage in the dynamic database versus on-demand
   computation. Consider market-group paths, type-to-category lookup,
   blueprint checks, and localization. Define cache ownership, invalidation,
   atomic rebuild, recovery, and access when the static release changes;
   compare representative performance and update direct SQL consumers.
2. **Static CLI:** Follow eve-sd's progress and output conventions. Replace or
   remove the old `static import-db` command.
3. **Models and localization:** Define how msgspec validation errors are
   surfaced. Preserve existing English output by default; decide how missing
   translations behave and whether other languages are in scope. Retain
   appropriate runtime checks for fields and relationships Argus relies on.
   SDE naming is not assumed to match ESI naming without verification.
4. **Outputs:** Define release-based export filenames and report provenance.
   Prevent collisions between releases sharing a build number; document the
   new output and configuration contracts.

Existing installations require a fresh eve-sd 0.6.0 database and initial
sync or import. Do not add a legacy database reader, automatic migration, or
build-number-to-release mapping. Do not silently delete, overwrite, or
reinterpret old stores or configuration. Document how to set up the new
database and replace old configuration.

## Schema and model maintenance

- Regenerate models for all datasets from the schemas of a known SDE release,
  then copy the complete msgspec package into
  `src/pfmsoft/eve_argus/esd/eve_sde_msgspec`. Record the source release and
  commands and options needed to reproduce it. Determine the exact workflow
  during implementation.
- Test the copied models and converters, review relevant schema and generated
  changes, and update affected consumers and derived logic. Run conversion and
  application tests against representative records. Package the updated models
  with Argus and publish a new point version using the project's release process.
- Unused dataset schema changes should not prevent unrelated Argus operations
  at runtime, even though their models are refreshed as part of a complete
  update. A change to a used dataset can still break conversion even for a
  field Argus does not use: generated msgspec converters reject unknown fields.
  Surface such failures clearly and update the models rather than silently
  accepting invalid data.
- Do not reject an entire SDE release solely because its release ID differs
  from the release used to generate models. Define any schema compatibility
  checks around the datasets actually read, not all available datasets.
- If a used dataset becomes incompatible, report the failure and the option to
  roll back to a compatible retained release through Argus. Do not silently
  use derived data from a different release or automatically roll back.
- A failed derived-data rebuild requires manual user intervention: fix the
  cause or roll back to a previous compatible retained release through Argus.
  A schema change in a required dataset is a likely cause. Report the affected
  dataset and underlying error when available.
- Report command failures on stderr with a nonzero exit status and no
  success-shaped output. Give the operation, relevant release and dataset
  when known, the underlying error, and an actionable recovery hint. If the
  static release changed before derived-data rebuilding failed, say so and
  identify the current release when known; do not imply the old release is
  still active.

## Implementation plan

1. Update the eve-sd dependency requirement and lockfile to 0.6.0 as part of
   implementation. Inventory all static readers and consumers, their required
   fields and transformations, publication rules, ordering, error behavior, and
   output contracts. Compare representative 0.6.0 records and schemas with the
   old import models, including renamed fields, optional fields, and dataset
   keys. Record any schema differences that require explicit conversion.
2. Choose the decisions above using a small representative integration or
   benchmark where needed. In particular, compare time and memory for full
   dataset reads and common report/export workloads before removing the
   existing derived storage. `get_records` loads a complete dataset; consider
   paged reads for large datasets. Use the supplied development database and
   generated models for representative inspection and benchmarks. Exercise
   candidate generated converters on representative records, including
   missing, null, and unexpected fields; decide how schema drift is detected
   and handled for used datasets.

   Benchmark observation, after removing the old derived store: an isolated
   copy of release `20261207T110646Z` contained 53,959 type records. One
   warm-cache run of `get_records` took 0.450 s and peaked at 480 MiB RSS;
   consuming pages of 1,000 took 0.928 s and 103 MiB, and pages of 5,000
   took 0.501 s and 164 MiB. All three had the same count and key sum. These
   are process peaks including imports, not incremental allocations. Paged
   consumption saves memory only where callers need not retain all records.
   The type export took 1.351 s and 380 MiB; market-group export took 0.044 s
   and 93 MiB. A price-summary report using three synthetic market orders
   took 0.517 s and 496 MiB. These single-run results are indicative, not
   performance guarantees or measurements of a full-sized market snapshot.
   No comparable old-store baseline was available.
3. Implement the chosen access and lifecycle boundary with `SdeDatabase.open`
   for an existing database, proper connection cleanup, and a single resolved
   release ID passed to every dataset read in one operation. Handle missing
   databases, missing releases/datasets, unsupported formats, tenant mismatches,
   and invalid records explicitly. Do not let a concurrent sync or rollback
   mix releases in one report. Do not expose per-operation release selection as
   an Argus setting or query option; rollback selects the retained release to
   make current. If derived data is stored in the dynamic
   database, record its release ID, build it initially, and rebuild it
   transactionally when Argus changes the current release in either direction.
   Prevent use with a different release. A reset to the same release does not
   trigger a rebuild. Address sync, rollback and reset failures and concurrent
   readers; the two databases do not share an automatic    transaction. If the static release has changed but rebuilding fails, report
   the failure, do not expose stale derived data, and require the user to fix
   the issue or explicitly roll back to a compatible retained release. Do not
   automatically roll back or silently retry.
4. Implement reset by staging a new database on the same filesystem as the
   destination, populating it from the selected local release or download,
   validating that the resulting database is usable, and closing it before
   replacing the old database atomically. Evaluate 0.6.0's seeded `create` or
   `init` plus `sync` for staging, including their filesystem requirements. On
   any failure before replacement, report the error, clean up only
   operation-owned staged files, and leave the old database usable. Require
   safe coordination with other readers and writers, including SQLite
   sidecars, before replacing the file; specify how this is enforced or
   communicated. Offline release files do not establish their tenant: the
   caller must supply files for the intended database tenant.
5. Replace the static settings, CLI, resources, and all directly dependent
   consumers. Account for derived market paths, published filtering, blueprint
   integrity behavior, and record ordering in the new design. Remove obsolete
   old-API code and tests rather than maintaining compatibility.
6. Document fresh setup, initial population, sync, current-release behavior,
   Argus rollback to a locally retained compatible release, and both reset
   sources: an existing release directory or a fresh download. Document the
   restriction on external database mutations,
   the offline tenant limitation, coordination with other database users,
   breaking configuration and output changes, and recovery. Once the model
   workflow is established, document regeneration, validation, consumer
   updates, and the required point release. Preserve legacy data until the user
   deliberately removes it.

## Acceptance and verification

- `uv run --no-sync eve-argus --help` starts successfully with eve-sd 0.6.0.
  The selected setup and update workflow creates or opens a usable database
  without overwriting existing data except through an explicit successful reset.
- Offline tests use small representative release fixtures or mocked external
  dependencies. Cover initialization, initial population, sync and reset,
  current-release selection, two releases sharing a build, missing/invalid
  data and configuration, and a current release changing between reads. Test
  a failed eve-sd sync leaves the previously usable release available. For
  reset, verify both source options, refusal of missing or conflicting sources,
  and successful replacement from the selected release. Verify failure during
  download, staging, or import leaves the existing database unchanged, and
  replacement errors are reported; also verify the chosen coordination
  safeguards.
- Verify `static` command names, options, defaults, output conventions, and
  `releases`/`rollback --release` behavior against eve-sd, except for the
  implicit Argus database path and Argus-specific reset.
- Verify failed commands emit useful errors on stderr, exit nonzero, and do
  not emit success-shaped output, including when a release change succeeds but
  derived-data rebuilding fails.
- Keep automated tests independent of the supplied development database;
  optionally use it for separately gated real-data checks.
- Cover conversion failures, schema drift in used datasets, unrelated changes
  to unused datasets, and the documented model-regeneration workflow without
  treating TypedDict casts or msgspec conversion as full JSON Schema validation.
- If derived data is stored in the dynamic database, verify rebuild and
  invalidation after initial population and release changes from sync,
  rollback, and reset, initiated by the Argus code changing the release.
  Verify a reset to the same release does not cause a rebuild. Test failed
  rebuilds and concurrent operations do not expose mismatched or partially
  rebuilt data, errors identify the issue when possible, and existing dynamic
  data remains intact. Cover manual recovery from an incompatible new release,
  including explicit rollback to a compatible retained release; verify there
  is no automatic rollback.
- Verify representative results for localization, published and unpublished
  records, derived market-group paths and membership, blueprints, maps, and
  report/export outputs. Use old results as a reference where useful, not as a
  compatibility requirement. Cover release-based filenames and provenance,
  including overwrite/collision behavior.
- Update existing fixture and CLI tests, run focused static and affected
  consumer tests first, then `uv run --no-sync pytest`,
  `uv run --no-sync ruff check`, and `uv run --no-sync ruff format --check`.
  Any optional real-data or live-network check should be clearly identified and
  separately gated.
