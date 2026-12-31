# Application architecture plans

This directory holds the application architecture plan and its focused package
and migration plans. Start with the parent plan, then read the plan for the
area you are changing.

## Parent plan

[Application architecture and code boundaries](./application-architecture.md)
is the **parent plan**. It defines the overall direction for package boundaries,
data ownership, storage, access APIs, resource lifetimes, and consumer workflows.
It also records open architecture questions and proposed implementation phases.

The parent plan includes the decision to use externally maintained snippets when
refactoring market-history and market-order summary generation.

## Focused plans

These plans refine parts of the parent architecture:

Each child plan must state its completion status near the top, before the
detailed design. Keep that status current and distinguish completed work from
remaining implementation or consumer migration.

| Plan | Scope | Progress |
| --- | --- | --- |
| [Eve Argus static data](./eve-argus-static-data.md) | Native static storage, manifest downloads, schema compatibility, localization, generation lifecycle, snapshots, and caller migration. | Native package and breaking static cutover implemented and validated. Legacy static commands, adapters, and cache ownership removed. |
| [ESI source package](./esi-source-package.md) | Typed EVE Swagger Interface (ESI) requests, acquisition through Eve Link, response conversion, errors, and one pinned compatibility date. No durable storage. | Standalone package implemented and validated. Broader consumer integration remains separate from the original package phase. |
| [Market-history package](./market-history-package.md) | Independent history storage, freshness, updates, transactional rolling summaries, and the subsequent fetch CLI cutover. | Package and `fetch market-history` cutover implemented and validated. Remaining legacy history readers and reports still need migration. |
| [Market-orders package](./market-orders-package.md) | Independent regional snapshots, latest-success retention, scoped queries, snippet summaries, and evaluation of optional caching over large volatile datasets. | Planning in progress; not implemented. Develop in isolation from consumers with breaking APIs and schema allowed. |

## How the plans fit together

- The parent plan defines the cross-package architecture.
- Static data provides release-pinned records and validation inputs.
- ESI source acquires typed responses without owning persistence.
- Market history uses both packages and owns history persistence and summaries.
- Market orders will use ESI source and own independent snapshots and scoped
  summaries. Its child plan compares query-time calculation and caching before
  choosing an implementation.
- Application workflows and CLI adapters compose these capabilities; they do not
  move presentation or report policy into source packages.

## Using these plans

Follow the [general prompt guidance](../readme.md). Select the active plan for
the task and distinguish approved decisions from proposals and historical notes.
Focused plans may supersede provisional details in the parent plan.

Read the completion status near the top of each child plan first. Older
handoffs and validation records describe their own implementation stages.
Check the latest handoff, current code, maintained tests, and application
documentation before implementing a change. Do not treat an older migration
description as a reason to restore removed compatibility paths.

The next market-history migration is to move remaining legacy readers and
reports to the new history store. Completing the static cutover did not migrate
their history data.