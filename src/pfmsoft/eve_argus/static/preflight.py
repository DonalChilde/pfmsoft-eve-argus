"""Advisory schema checks that never import records or publish Argus databases."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from pfmsoft.eve_sd.errors import DatasetNotFoundError

from pfmsoft.eve_argus.static.importer import _source_schemas
from pfmsoft.eve_argus.static.metadata import (
    SUPPORTED_DATASETS,
    SUPPORTED_SDE_BUILD_NUMBER,
    SUPPORTED_SDE_RELEASE_ID,
    check_schemas,
)
from pfmsoft.eve_argus.static.models import SchemaComparison
from pfmsoft.eve_argus.static.read_snapshot import ArgusSnapshot
from pfmsoft.eve_argus.static.release_source import (
    ReleaseSource,
    SourceDatasetNotFoundError,
)

type ChangelogCoverage = Literal[
    "complete", "unavailable", "incomplete", "candidate-older", "not-checked"
]


@dataclass(frozen=True, slots=True, kw_only=True)
class SchemaFieldChange:
    """One field entry from the official schema changelog."""

    field: str
    change: str | None
    renamed_from: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SchemaTableChange:
    """One table entry, with its field changes and optional rename."""

    table: str
    fields: tuple[SchemaFieldChange, ...]
    change: str | None
    renamed_from: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SchemaChange:
    """Schema changes that apply after an official build threshold."""

    after_build_number: int
    date: str
    tables: tuple[SchemaTableChange, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class SchemaPreflightReport:
    """Candidate-bound advisory result, including coverage and actual comparisons."""

    supported_release_id: str
    supported_build_number: int
    candidate_release_id: str
    candidate_build_number: int
    tenant: str
    changelog_coverage: ChangelogCoverage
    changelog_reason: str | None
    relevant_changes: tuple[SchemaChange, ...]
    datasets_compared: tuple[str, ...]
    comparison: SchemaComparison
    complete: bool
    recommended_action: str


def _text(
    record: Mapping[str, object], key: str, *, required: bool = False
) -> str | None:
    value = record.get(key)
    if value is None and not required:
        return None
    if not isinstance(value, str):
        raise ValueError(f"Invalid schema changelog field: {key}")
    return value


def _field_change(value: object) -> SchemaFieldChange:
    if not isinstance(value, Mapping):
        raise ValueError("Schema changelog field entry is not an object")
    field = _text(value, "field", required=True)
    if field is None:
        raise ValueError("Schema changelog field name is missing")
    return SchemaFieldChange(
        field=field,
        change=_text(value, "change"),
        renamed_from=_text(value, "renamedFrom"),
    )


def _table_change(value: object) -> SchemaTableChange:
    if not isinstance(value, Mapping):
        raise ValueError("Schema changelog table entry is not an object")
    table = _text(value, "table", required=True)
    fields = value.get("fields")
    if table is None or not isinstance(fields, list):
        raise ValueError("Schema changelog table requires a name and field list")
    return SchemaTableChange(
        table=table,
        fields=tuple(_field_change(item) for item in fields),
        change=_text(value, "change"),
        renamed_from=_text(value, "renamedFrom"),
    )


def _schema_change(record: Mapping[str, object]) -> SchemaChange:
    build = record.get("afterBuildNumber")
    date = _text(record, "date", required=True)
    tables = record.get("tables")
    if (
        type(build) is not int
        or build < 0
        or date is None
        or not isinstance(tables, list)
    ):
        raise ValueError("Schema changelog requires afterBuildNumber, date and tables")
    return SchemaChange(
        after_build_number=build,
        date=date,
        tables=tuple(_table_change(item) for item in tables),
    )


def _read_changelog(
    source: ReleaseSource,
) -> tuple[ChangelogCoverage, str | None, tuple[SchemaChange, ...]]:
    if source.build_number < SUPPORTED_SDE_BUILD_NUMBER:
        return (
            "candidate-older",
            "Candidate predates the supported build; all supported schemas compared.",
            (),
        )
    try:
        records = tuple(source.records("_schemaChangelog"))
    except SourceDatasetNotFoundError, DatasetNotFoundError:
        return (
            "unavailable",
            "Official schema changelog is missing; all supported schemas compared.",
            (),
        )
    try:
        history = tuple(_schema_change(record) for record in records)
    except ValueError as error:
        return (
            "incomplete",
            f"Invalid schema changelog: {error}; all supported schemas compared.",
            (),
        )
    if (
        not history
        or min(item.after_build_number for item in history) > SUPPORTED_SDE_BUILD_NUMBER
    ):
        return (
            "incomplete",
            "Changelog cannot cover the supported build; all schemas compared.",
            (),
        )
    return "complete", None, history


def _relevant_changes(
    history: tuple[SchemaChange, ...], *, candidate_build: int
) -> tuple[SchemaChange, ...]:
    relevant: list[SchemaChange] = []
    for item in sorted(history, key=lambda entry: entry.after_build_number):
        # Thresholds describe changes after that build, not at it.
        if not (
            SUPPORTED_SDE_BUILD_NUMBER <= item.after_build_number < candidate_build
        ):
            continue
        tables = tuple(
            table
            for table in item.tables
            if table.table in SUPPORTED_DATASETS
            or table.renamed_from in SUPPORTED_DATASETS
        )
        if tables:
            relevant.append(
                SchemaChange(
                    after_build_number=item.after_build_number,
                    date=item.date,
                    tables=tables,
                )
            )
    return tuple(relevant)


def check_source_schema(
    source: ReleaseSource, *, use_changelog: bool = True
) -> SchemaPreflightReport:
    """Check a pinned source against the packaged schema baseline.

    The caller owns the source context. Missing, incomplete or out-of-range
    history causes an explicit full comparison. Set ``use_changelog=False``
    to compare all schemas without reading any source records. Source-integrity
    errors propagate. Import must still compare the actual schemas before
    publication; this report never authorizes a different or changed source.
    """
    if use_changelog:
        coverage, reason, history = _read_changelog(source)
    else:
        coverage, reason, history = (
            "not-checked",
            "Changelog not requested; all supported schemas compared.",
            (),
        )
    changes: tuple[SchemaChange, ...] = ()
    selected = SUPPORTED_DATASETS
    if coverage == "complete":
        changes = _relevant_changes(history, candidate_build=source.build_number)
        affected = {
            name
            for item in changes
            for table in item.tables
            for name in (table.table, table.renamed_from)
            if name in SUPPORTED_DATASETS
        }
        selected = tuple(name for name in SUPPORTED_DATASETS if name in affected)
    schemas = _source_schemas(source, datasets=selected)
    comparison = check_schemas(schemas, datasets=selected)
    if not comparison.compatible:
        action = "Update Argus schema/model support before importing this candidate."
    elif not selected:
        action = (
            "No schema changes recorded. Import will still check all actual schemas."
        )
    else:
        action = "Compared schemas match. Import will still check all actual schemas."
    return SchemaPreflightReport(
        supported_release_id=SUPPORTED_SDE_RELEASE_ID,
        supported_build_number=SUPPORTED_SDE_BUILD_NUMBER,
        candidate_release_id=source.release_id,
        candidate_build_number=source.build_number,
        tenant=source.tenant,
        changelog_coverage=coverage,
        changelog_reason=reason,
        relevant_changes=changes,
        datasets_compared=selected,
        comparison=comparison,
        complete=True,
        recommended_action=action,
    )


def check_active_schema(
    source: ReleaseSource, *, snapshot: ArgusSnapshot
) -> SchemaComparison:
    """Compare a source with a pinned generation without importing records.

    The caller owns both contexts. This checks all source schemas and only
    compares datasets retained by the snapshot; it does not check the baseline.
    """
    schemas = _source_schemas(source, datasets=SUPPORTED_DATASETS)
    return snapshot.schema_compatibility(schemas)
