"""Tests for non-importing, changelog-first schema preflight."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from pfmsoft.eve_argus.settings import get_settings
from pfmsoft.eve_argus.static.importer import import_release
from pfmsoft.eve_argus.static.metadata import (
    SUPPORTED_DATASETS,
    SUPPORTED_SDE_BUILD_NUMBER,
    supported_schemas,
)
from pfmsoft.eve_argus.static.preflight import check_source_schema
from pfmsoft.eve_argus.static.release_source import SourceDatasetNotFoundError

BUILD = SUPPORTED_SDE_BUILD_NUMBER


@dataclass
class Source:
    """Controlled source that rejects attempts to import dataset records."""

    release_id: str = "candidate"
    build_number: int = BUILD + 10
    tenant: str = "tranquility"
    schemas: dict[str, dict[str, object]] = field(default_factory=supported_schemas)
    changelog: list[dict[str, object]] | None = field(
        default_factory=lambda: [
            {"afterBuildNumber": 2960198, "date": "2025-09-16", "tables": []}
        ]
    )
    events: list[str] = field(default_factory=list)

    def schema(self, dataset: str) -> dict[str, object]:
        """Read only an explicitly requested candidate schema."""
        self.events.append(dataset)
        if dataset not in self.schemas:
            raise SourceDatasetNotFoundError(dataset)
        return self.schemas[dataset]

    def records(self, dataset: str) -> Iterable[Mapping[str, object]]:
        """Expose official changelog records, never static dataset contents."""
        assert dataset == "_schemaChangelog"
        self.events.append(dataset)
        if self.changelog is None:
            raise SourceDatasetNotFoundError(dataset)
        return self.changelog


def _change(*, after_build: int = BUILD, dataset: str = "types") -> dict[str, object]:
    return {
        "afterBuildNumber": after_build,
        "date": "2026-12-25",
        "tables": [
            {"table": dataset, "fields": [{"field": "name", "change": "updated"}]}
        ],
    }


@pytest.mark.parametrize("unrelated", [False, True])
def test_no_relevant_entries_do_not_claim_schema_comparison(unrelated: bool) -> None:
    """Report no recorded changes without loading or claiming to match schemas."""
    source = Source()
    if unrelated:
        assert source.changelog is not None
        source.changelog.append(_change(dataset="certificates"))
    report = check_source_schema(source)
    assert report.changelog_coverage == "complete"
    assert report.datasets_compared == ()
    assert report.comparison.matched == ()
    assert report.relevant_changes == ()
    assert report.complete
    assert "no schema changes recorded" in report.recommended_action.lower()
    assert source.events == ["_schemaChangelog"]


@pytest.mark.parametrize("outcome", ["matching", "changed", "missing"])
def test_relevant_entries_compare_only_affected_schemas(outcome: str) -> None:
    """Separate logged changes from confirmed differences and report missing datasets."""
    source = Source()
    assert source.changelog is not None
    source.changelog.append(_change())
    if outcome == "changed":
        source.schemas["types"]["new-field"] = {"type": "string"}
    elif outcome == "missing":
        source.schemas.pop("types")
    report = check_source_schema(source)
    assert source.events == ["_schemaChangelog", "types"]
    assert report.datasets_compared == ("types",)
    assert report.relevant_changes[0].after_build_number == BUILD
    assert report.relevant_changes[0].tables[0].fields[0].field == "name"
    assert report.complete
    assert report.comparison.matched == (("types",) if outcome == "matching" else ())
    assert report.comparison.changed == (("types",) if outcome == "changed" else ())
    assert report.comparison.missing == (("types",) if outcome == "missing" else ())


@pytest.mark.parametrize("history", ["missing", "malformed", "truncated"])
def test_unavailable_history_explicitly_compares_all_schemas(history: str) -> None:
    """Never turn absent or unusable history into an unchecked success."""
    source = Source()
    if history == "missing":
        source.changelog = None
    elif history == "malformed":
        source.changelog = [{"afterBuildNumber": "invalid"}]
    else:
        source.changelog = [_change(after_build=BUILD + 1)]
    report = check_source_schema(source)
    assert report.changelog_coverage == (
        "unavailable" if history == "missing" else "incomplete"
    )
    assert report.changelog_reason
    assert report.datasets_compared == SUPPORTED_DATASETS
    assert report.comparison.matched == SUPPORTED_DATASETS
    assert source.events == ["_schemaChangelog", *SUPPORTED_DATASETS]
    assert report.complete


@pytest.mark.parametrize("missing", ["changelog", "schema"])
def test_source_neutral_missing_dataset_is_reported(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    """Handle a missing source dataset without requiring Eve-SD exceptions."""
    from pfmsoft.eve_argus.static import SourceDatasetNotFoundError

    source = Source()
    if missing == "changelog":

        def records(dataset: str) -> Iterable[Mapping[str, object]]:
            raise SourceDatasetNotFoundError(dataset)

        monkeypatch.setattr(source, "records", records)
    else:
        assert source.changelog is not None
        source.changelog.append(_change())
        original = source.schema

        def schema(dataset: str) -> dict[str, object]:
            if dataset == "types":
                raise SourceDatasetNotFoundError(dataset)
            return original(dataset)

        monkeypatch.setattr(source, "schema", schema)

    report = check_source_schema(source)
    if missing == "changelog":
        assert report.changelog_coverage == "unavailable"
        assert report.datasets_compared == SUPPORTED_DATASETS
    else:
        assert report.comparison.missing == ("types",)
    assert report.complete


def test_older_candidate_uses_direct_comparison() -> None:
    """Compare older candidates without applying forward changelog semantics."""
    source = Source(build_number=BUILD - 1)
    report = check_source_schema(source)
    assert report.changelog_coverage == "candidate-older"
    assert report.datasets_compared == SUPPORTED_DATASETS
    assert source.events == list(SUPPORTED_DATASETS)


def test_direct_comparison_skips_changelog_and_checks_every_schema() -> None:
    """Callers can compare all schemas without requesting source records."""
    source = Source()
    report = check_source_schema(source, use_changelog=False)
    assert report.changelog_coverage == "not-checked"
    assert report.datasets_compared == SUPPORTED_DATASETS
    assert report.comparison.matched == SUPPORTED_DATASETS
    assert source.events == list(SUPPORTED_DATASETS)


@pytest.mark.parametrize(
    "after_build,expected", [(BUILD - 1, False), (BUILD, True), (BUILD + 10, False)]
)
def test_after_build_interval_boundaries(after_build: int, expected: bool) -> None:
    """An afterBuildNumber entry applies strictly after that build, not at it."""
    source = Source()
    assert source.changelog is not None
    source.changelog.append(_change(after_build=after_build))
    report = check_source_schema(source)
    assert bool(report.relevant_changes) is expected
    assert report.datasets_compared == (("types",) if expected else ())


def test_import_rechecks_actual_schemas_after_preflight(tmp_path: Path) -> None:
    """An advisory check cannot authorize a source whose schemas changed afterwards."""
    source = Source()
    report = check_source_schema(source)
    assert report.complete and report.comparison.compatible
    source.schemas["types"] = {"type": "object"}
    with pytest.raises(ValueError, match="types"):
        import_release(get_settings(tmp_path), source=source)
    assert not (tmp_path / "static" / "releases").exists()


@pytest.mark.parametrize("error_type", [OSError, LookupError])
def test_source_failure_is_not_a_successful_fallback(
    monkeypatch: pytest.MonkeyPatch, error_type: type[Exception]
) -> None:
    """Propagate source-integrity failures instead of hiding them as missing history."""
    source = Source()

    def records(dataset: str) -> Iterable[Mapping[str, object]]:
        raise error_type("corrupt source metadata")

    monkeypatch.setattr(source, "records", records)
    with pytest.raises(error_type, match="corrupt source metadata"):
        check_source_schema(source)


def test_renamed_supported_dataset_is_still_checked() -> None:
    """Do not lose a supported dataset when a changelog table renames it."""
    source = Source()
    source.schemas.pop("types")
    assert source.changelog is not None
    source.changelog.append(
        {
            "afterBuildNumber": BUILD,
            "date": "2026-12-25",
            "tables": [{"table": "renamedTypes", "renamedFrom": "types", "fields": []}],
        }
    )
    report = check_source_schema(source)
    assert report.datasets_compared == ("types",)
    assert report.comparison.missing == ("types",)
    assert report.relevant_changes[0].tables[0].renamed_from == "types"
