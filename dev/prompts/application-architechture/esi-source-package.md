# EVE ESI source package

## Status

**Active implementation plan.**

This plan builds a working ESI source package in isolation. Do not migrate
consuming application workflows as part of this work. After the package meets
its completion criteria, prepare a separate plan for integrating it with
Eve-Argus consumers.

Read the relevant ESI sections in
[`application-architecture.md`](./application-architecture.md) and verify the
current code before each implementation slice. This plan refines that
architecture for the isolated package phase.

## Goal

Provide a small, typed Eve-Argus package that constructs ESI requests through
`pfmsoft-eve-link`, consumes their results, and converts successful responses
into validated Eve-Argus ESI models.

The source package must be useful and testable on its own. It must not own
durable persistence or report workflows.

## Boundary

Use the existing `pfmsoft.eve_argus.esi` package as the starting point.

The package owns:

- typed ESI request construction for supported operations;
- execution through an injected `EveLink` client;
- request batching that is specific to an ESI operation, such as universe
  name lookups;
- conversion and validation of successful ESI responses into typed
  Eve-Argus response models;
- source-level errors and response metadata needed to describe fetch outcomes;
- a small, documented public package surface.

The package does not own:

- creating or configuring `EveLink`, credentials, or application settings;
- HTTP transport, authentication, rate limiting, HTTP caching, or generic
  pagination, which belong to `eve-link`;
- update-if-expired policy, database writes, transactions, or persistence;
- application workflows, reports, CLI commands, or presentation;
- dataset-specific business calculations.

Consumers may pass an `EveLink` instance and receive typed source results.
They must not pass database connections into this package.

## Current implementation

The current source code is split across:

- `src/pfmsoft/eve_argus/esi/fetch.py`: builds `EsiRequest` values, executes
  jobs, and returns `EsiResult` values;
- `src/pfmsoft/eve_argus/esi/validate.py`: validates successful results and
  converts them into response models;
- `src/pfmsoft/eve_argus/esi/models.py`: defines Pydantic response models;
- `src/pfmsoft/eve_argus/fetch_esi/`: combines source calls with freshness
  checks and database writes.

Existing source operations cover market history, system cost indices, regional
market orders, market prices, universe names, corporation industry jobs,
corporation blueprints, universe type IDs, and regional market type IDs.
Universe name requests are batched to fit ESI's request-body limit.

The current ESI source tests are mixed into broader test modules. Add focused
tests under `tests/pfmsoft/eve_argus/esi/` so the source package can be tested
without running consumer workflows.

## Implementation decisions

- Keep the package focused on source acquisition and response conversion.
- Inject `EveLink`; do not create a second HTTP client or duplicate its policies.
- Preserve request correlation, receipt time, optional expiry, and the
  original success or failure outcome.
- Consume and close each `EveLink` job before returning. Propagate cancellation
  and unexpected job errors.
- Do not turn ESI failures into success-shaped empty data.
- Validate language, endpoint inputs, and authorization identity before making
  requests.
- Keep operation-specific batching in this package. Preserve the correlation
  and outcome of each result in a batch; do not discard partial failures.
- Use explicit, typed errors for invalid or incomplete response data. Keep
  transport/job failures distinct from response-validation failures.
- Inspect the actual `eve-link` contract before implementing schema-change
  reporting. Use response/schema metadata when `eve-link` exposes it. Otherwise
  report typed model-validation failures as incompatibility diagnostics; do
  not invent a parallel schema registry or duplicate `eve-link` machinery.
- Keep the current `esi.fetch` and `esi.validate` entry points callable by
  existing consumers during this isolated phase. Do not edit `fetch_esi`,
  application workflows, report code, CLI code, or their persistence policy.
  If a package change requires a consumer change, record it for the later
  integration plan instead.

## Work plan

Complete these steps in order. Keep each change focused, tested, and committed.

### 1. Verify the source contract

- Read the installed `pfmsoft-eve-link` request, job, result, error, and
  cancellation APIs.
- Confirm which endpoint operations are required by the current source layer.
- Confirm how `eve-link` handles pagination, authentication, rate limits,
  caching, response headers, and request correlation.
- Inspect the existing `esi` models and nearby tests. Treat observed behavior
  as evidence; do not infer undocumented `eve-link` behavior.
- Record a concise package API and error contract before broad edits.

**Exit criterion:** the package's responsibilities and the boundary with
`eve-link` are explicit, with no unresolved assumption about job lifetime or
result correlation.

### 2. Define the package API

- Establish which request, response, result, metadata, and error types callers
  may import from `pfmsoft.eve_argus.esi`.
- Separate request execution from response conversion in the public contract.
- Define single-result and multi-result behavior, including empty batches,
  partial failures, and malformed correlation data.
- Preserve response receipt and expiry timestamps in a consistent representation.
- Keep endpoint-specific models in the ESI package unless they carry business
  semantics owned by another capability.

**Exit criterion:** the source package exposes a small typed contract without
exposing database, CLI, or report types.

### 3. Complete request construction and execution

- Implement or refine request functions for every operation in the supported
  source list.
- Validate required IDs, language values, credentials, and other request
  arguments before submitting work.
- Preserve compatibility dates and authorization identity in authenticated
  requests.
- Consume complete `eve-link` jobs and close them on success, failure, and
  cancellation.
- Batch universe-name lookups within the documented ESI limit and retain
  request/result correlation.
- Let `eve-link` own transport concerns, pagination, retries, rate limiting,
  authentication, and HTTP caching.

**Exit criterion:** every supported operation creates the expected typed
request and returns its complete source outcome without hidden failures.

### 4. Complete response conversion

- Convert successful ESI responses into validated Eve-Argus response models.
- Retain request parameters needed to identify the returned dataset.
- Preserve receipt and expiry metadata; handle missing or invalid metadata
  explicitly.
- Validate the result type before reading response data.
- Give model-validation failures enough endpoint and field context to diagnose
  an ESI schema or payload change.
- Define and test how multi-request operations combine or expose individual
  validated responses without losing failures.

**Exit criterion:** all supported successful response shapes convert into
typed models, and invalid, incomplete, or failed results remain explicit.

### 5. Add isolated tests and package documentation

Add focused tests for:

- each supported request's operation ID, parameters, headers, and authorization;
- successful result conversion and metadata preservation;
- ESI failure results and job-level failures;
- job cleanup and cancellation propagation;
- missing request correlation and missing receipt/expiry metadata;
- malformed response data and useful validation errors;
- language validation before network work;
- universe-name batching, empty input, result ordering, and partial failures;
- schema-change diagnostics supported by the observed `eve-link` contract.

Mock `EveLink` at the package boundary. Tests must not use live ESI, credentials,
or network access. Document only the source package's public contract and
ownership boundary.

**Exit criterion:** the focused test suite verifies source behavior without
requiring application databases, CLI context, or report fixtures.

### 6. Verify the package before integration

- Run the focused `esi` package tests.
- Run Ruff, formatting, and `ty` checks for the changed package and tests.
- Run the full maintained test suite to detect accidental breakage in current
  consumers, without changing those consumers in this phase.
- Confirm the package imports through its public surface and performs a
  successful mocked request-to-model flow.
- Record completed behavior, validation results, and any limits in this prompt.

**Exit criterion:** the source package is independently usable, fully tested
against a mocked `eve-link` boundary, and its existing consumers still pass.

## Stop boundary

Stop after the package passes the preceding criteria. Do not migrate storage
updates or consumer workflows in this plan.

The next task is to write a separate integration plan. That plan should map
each consumer to the new source contract, identify which existing
`fetch_esi` responsibilities remain with storage owners, and specify the
integration order and regression tests. Do not begin that integration until
the separate plan is reviewed.
