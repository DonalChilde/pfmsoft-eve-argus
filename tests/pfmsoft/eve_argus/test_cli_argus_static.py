"""Tests for explicit offline commands over Argus-owned static databases."""

import json
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from pfmsoft.eve_sd import SdeDatabase
from pfmsoft.eve_sd.errors import DatasetNotFoundError
from typer.testing import CliRunner

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.settings import SETTINGS_KEY, get_settings
from pfmsoft.eve_argus.static.metadata import SUPPORTED_DATASETS, supported_schemas
from pfmsoft.eve_argus.static.models import LANGUAGES
from pfmsoft.eve_argus.static.settings import StaticSettings
from pfmsoft.eve_argus.static.source import SdeReleaseSource


def _source(*, name: str = "Mineral") -> Mock:
    source = Mock(spec=SdeReleaseSource)
    source.release_id = "20261217T111834Z"
    source.build_number = 3857798
    source.tenant = "tranquility"
    source.schema.side_effect = supported_schemas().__getitem__
    source.records.side_effect = {
        "marketGroups": [
            {"marketGroupID": 10, "hasTypes": True, "name": {"en": "Root"}}
        ],
        "types": [
            {
                "typeID": 34,
                "groupID": 1,
                "published": True,
                "marketGroupID": 10,
                "name": {"en": name},
            }
        ],
        "groups": [
            {"groupID": 1, "categoryID": 1, "name": dict.fromkeys(LANGUAGES, "Group")}
        ],
        "categories": [
            {
                "categoryID": 1,
                "published": True,
                "name": dict.fromkeys(LANGUAGES, "Category"),
            }
        ],
        "metaGroups": [],
        "mapRegions": [],
        "mapSolarSystems": [],
        "industryActivities": [],
        "typeMaterials": [],
        "blueprints": [],
    }.__getitem__
    return source


def _local_release(
    root: Path, *, release: str, build: int, name: str, incompatible: bool = False
) -> Path:
    directory = root / release
    (directory / "data").mkdir(parents=True)
    (directory / "schemas").mkdir()
    schemas = supported_schemas()
    if incompatible:
        schemas["types"]["$comment"] = "Unsupported newer schema"
    records: dict[str, list[dict[str, object]]] = {
        "categories": [
            {"categoryID": 1, "name": {"en": "Category"}, "published": True}
        ],
        "groups": [
            {"groupID": 1, "categoryID": 1, "name": {"en": "Group"}, "published": True}
        ],
        "marketGroups": [
            {"marketGroupID": 10, "hasTypes": True, "name": {"en": "Root"}}
        ],
        "types": [
            {
                "typeID": 34,
                "groupID": 1,
                "marketGroupID": 10,
                "name": {"en": name},
                "published": True,
            }
        ],
    }
    tables = {}
    for dataset, schema in schemas.items():
        tables[dataset] = {
            "version": release,
            "jsonl": {
                "url": f"https://example.invalid/{dataset}.jsonl",
                "recordSchemaUrl": f"https://example.invalid/{dataset}.schema.json",
            },
        }
        (directory / "schemas" / f"{dataset}.schema.json").write_text(
            json.dumps(schema)
        )
        (directory / "data" / f"{dataset}.jsonl").write_text(
            "".join(json.dumps(record) + "\n" for record in records.get(dataset, []))
        )
    (directory / f"{release}-manifest.json").write_text(
        json.dumps(
            {
                "release": release,
                "buildNumber": build,
                "releaseDate": f"{release[:4]}-{release[4:6]}-{release[6:8]}T00:00:00Z",
                "tables": tables,
            }
        )
    )
    return directory


def test_real_source_upgrade_preserves_active_generation_on_schema_mismatch(
    tmp_path: Path,
) -> None:
    """Import local Eve-SD releases and keep the old generation after rejection."""
    settings = get_settings(tmp_path / "application")
    source_db = tmp_path / "source.sqlite"
    first_release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Original"
    )
    with SdeDatabase.create(source_db, tenant="tranquility", source=first_release):
        pass
    runner = CliRunner()
    context = {SETTINGS_KEY: settings}
    args = ["static", "import", "--from", str(source_db), "--offline"]
    check_args = ["static", "check-schema", "--from", str(source_db)]
    check = runner.invoke(app, check_args, obj=context)
    assert check.exit_code == 0, (check.output, check.exception)
    first = runner.invoke(app, args, obj=context)
    assert first.exit_code == 0, (first.output, first.exception)
    generation = json.loads(first.stdout)
    generation_id = generation["generation_id"]
    from pfmsoft.eve_argus.static import open_static_snapshot

    with open_static_snapshot(settings) as snapshot:
        generation_path = snapshot.database
    original = generation_path.read_bytes()

    incompatible = _local_release(
        tmp_path,
        release="20261218T111834Z",
        build=3857799,
        name="Unsupported",
        incompatible=True,
    )
    with SdeDatabase.open(source_db) as database:
        database.sync(incompatible)
    check = runner.invoke(app, check_args, obj=context)
    assert check.exit_code == 1
    assert json.loads(check.stdout)["comparison"]["changed"] == ["types"]
    rejected = runner.invoke(app, args, obj=context)
    assert rejected.exit_code == 1
    assert "types" in rejected.stderr
    assert "update Eve Argus" in rejected.stderr
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == generation_id
        assert snapshot.type(34).name == "Original"
    assert generation_path.read_bytes() == original

    compatible = _local_release(
        tmp_path, release="20261219T111834Z", build=3857800, name="Updated"
    )
    with SdeDatabase.open(source_db) as database:
        database.sync(compatible)
    updated = runner.invoke(app, args, obj=context)
    assert updated.exit_code == 0, (updated.output, updated.exception)
    assert json.loads(updated.stdout)["generation_id"] != generation_id
    assert generation_path.read_bytes() == original
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.type(34).name == "Updated"
    assert not settings.eve_link_settings.eve_sd_settings.sde_database_file.exists()
    assert not settings.argus_dynamic_database.exists()


def test_argus_static_commands_load_without_legacy_adapters(
    tmp_path: Path, run_without_legacy_static: Callable[..., None]
) -> None:
    """Run native static commands without importing legacy lifecycle modules."""
    run_without_legacy_static(
        """
import json
import sys
from pathlib import Path

from typer.testing import CliRunner

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.settings import SETTINGS_KEY, get_settings

settings = get_settings(Path(sys.argv[1]))
runner = CliRunner()
supported = runner.invoke(app, ["static", "supported"], obj={SETTINGS_KEY: settings})
assert supported.exit_code == 0, (supported.output, supported.exception)
assert "types" in json.loads(supported.stdout)["datasets"]
initialized = runner.invoke(
    app, ["static", "init", "--argus-static", "--offline"],
    obj={SETTINGS_KEY: settings},
)
assert initialized.exit_code == 0, (initialized.output, initialized.exception)
assert Path(json.loads(initialized.stdout)["catalog"]).exists()
""",
        str(tmp_path),
    )


def test_initialize_argus_storage_offline_without_replacing_catalog(
    tmp_path: Path,
) -> None:
    """Create an empty Argus catalog and refuse to replace it on a second init."""
    settings = get_settings(tmp_path)
    paths = StaticSettings.from_application(settings)
    runner = CliRunner()
    args = ["static", "init", "--argus-static", "--offline"]
    result = runner.invoke(app, args, obj={SETTINGS_KEY: settings})
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {"catalog": str(paths.catalog)}
    assert "restart" in result.stderr.lower()
    before = paths.catalog.read_bytes()
    second = runner.invoke(app, args, obj={SETTINGS_KEY: settings})
    assert second.exit_code == 1
    assert second.stdout == ""
    assert paths.catalog.read_bytes() == before
    assert not settings.argus_dynamic_database.exists()
    assert not settings.eve_link_settings.eve_sd_settings.sde_database_file.exists()

    from pfmsoft.eve_argus.static import import_release, list_generations

    assert list_generations(settings) == ()
    imported = import_release(settings, source=_source())
    assert list_generations(settings)[0].generation_id == imported.generation_id
    after_import = runner.invoke(app, args, obj={SETTINGS_KEY: settings})
    assert after_import.exit_code == 1
    assert list_generations(settings)[0].generation_id == imported.generation_id


def test_initialize_help_describes_argus_offline_option(tmp_path: Path) -> None:
    """Advertise Argus initialization without creating storage."""
    settings = get_settings(tmp_path)
    result = CliRunner().invoke(
        app, ["static", "init", "--help"], obj={SETTINGS_KEY: settings}
    )
    assert result.exit_code == 0
    assert "--argus-static" in result.stdout
    assert "--offline" in result.stdout
    assert not StaticSettings.from_application(settings).root.exists()


@pytest.mark.parametrize(
    ("command", "replacement"),
    [
        ("create", "import"),
        ("sync", "import"),
        ("reset", "import"),
        ("rollback", "activate"),
        ("releases", "generations"),
    ],
)
def test_legacy_lifecycle_help_identifies_store_and_native_command(
    tmp_path: Path, command: str, replacement: str
) -> None:
    """Distinguish legacy lifecycle operations from Argus generations."""
    settings = get_settings(tmp_path)
    result = CliRunner().invoke(
        app, ["static", command, "--help"], obj={SETTINGS_KEY: settings}
    )
    assert result.exit_code == 0
    assert "legacy" in result.stdout.lower()
    assert replacement in result.stdout
    assert not StaticSettings.from_application(settings).root.exists()
    assert not settings.argus_dynamic_database.exists()


def test_import_help_identifies_native_opt_in_readers(tmp_path: Path) -> None:
    """Explain that imports do not change the default legacy readers."""
    settings = get_settings(tmp_path)
    result = CliRunner().invoke(
        app, ["static", "import", "--help"], obj={SETTINGS_KEY: settings}
    )
    assert result.exit_code == 0
    assert "--argus-static" in result.stdout
    assert "legacy" in result.stdout.lower()
    assert not StaticSettings.from_application(settings).root.exists()


@pytest.mark.parametrize(
    "options,expected",
    [
        (["--argus-static"], "--offline"),
        (["--argus-static", "--offline", "--tenant", "tranquility"], "--tenant"),
        (["--offline"], "--argus-static"),
    ],
)
def test_initialize_rejects_ambiguous_options_without_side_effects(
    tmp_path: Path, options: list[str], expected: str
) -> None:
    """Reject missing offline confirmation and options for the wrong store."""
    settings = get_settings(tmp_path)
    result = CliRunner().invoke(
        app, ["static", "init", *options], obj={SETTINGS_KEY: settings}
    )
    assert result.exit_code == 1
    assert expected in result.stderr
    assert not StaticSettings.from_application(settings).root.exists()
    assert not settings.argus_dynamic_database.exists()


def test_import_inspect_and_activate_argus_generations(tmp_path: Path) -> None:
    """Operate on retained Argus generations without changing legacy source storage."""
    settings = get_settings(tmp_path)
    runner = CliRunner()
    context = {SETTINGS_KEY: settings}
    source_path = settings.eve_link_settings.eve_sd_settings.sde_database_file
    with patch(
        "pfmsoft.eve_argus.cli.static.open_release_source",
        return_value=nullcontext(_source()),
    ) as opened:
        first = runner.invoke(
            app,
            ["static", "import", "--offline", "--release", "20261217T111834Z"],
            obj=context,
        )
    assert first.exit_code == 0, first.output
    first_generation = json.loads(first.stdout)
    opened.assert_called_once_with(source_path, release="20261217T111834Z")
    assert "restart" in first.stderr.lower()
    assert not source_path.exists()
    assert not settings.argus_dynamic_database.exists()
    with patch(
        "pfmsoft.eve_argus.cli.static.open_release_source",
        return_value=nullcontext(_source(name="Changed")),
    ):
        second = runner.invoke(app, ["static", "import", "--offline"], obj=context)
    assert second.exit_code == 0, second.output
    second_generation = json.loads(second.stdout)

    listed = runner.invoke(
        app, ["static", "generations", "--indent", "-1"], obj=context
    )
    assert listed.exit_code == 0, listed.output
    generations = json.loads(listed.stdout)
    assert len(generations) == 2
    assert generations[0]["generation_id"] == second_generation["generation_id"]
    assert [entry["is_active"] for entry in generations] == [True, False]

    reports = runner.invoke(app, ["static", "import-reports"], obj=context)
    assert reports.exit_code == 0, reports.output
    assert len(json.loads(reports.stdout)) == 2
    report = runner.invoke(
        app,
        ["static", "import-reports", "--import-id", first_generation["import_id"]],
        obj=context,
    )
    assert report.exit_code == 0, report.output
    assert json.loads(report.stdout)["dataset_counts"] == {
        "marketGroups": 1,
        "types": 1,
        "groups": 1,
        "categories": 1,
        "metaGroups": 0,
        "mapRegions": 0,
        "mapSolarSystems": 0,
        "industryActivities": 0,
        "typeMaterials": 0,
        "blueprints": 0,
    }
    assert len(json.loads(report.stdout)["fallbacks"]) == 14
    assert (
        sum(row["count"] for row in json.loads(report.stdout)["fallback_counts"]) == 14
    )
    summaries = runner.invoke(
        app, ["static", "import-reports", "--summary"], obj=context
    )
    assert summaries.exit_code == 0, summaries.output
    summary_rows = json.loads(summaries.stdout)
    assert len(summary_rows) == 2
    assert all("fallbacks" not in row for row in summary_rows)
    summary = runner.invoke(
        app,
        [
            "static",
            "import-reports",
            "--summary",
            "--import-id",
            first_generation["import_id"],
        ],
        obj=context,
    )
    assert summary.exit_code == 0, summary.output
    result = json.loads(summary.stdout)
    assert result["dataset_counts"] == json.loads(report.stdout)["dataset_counts"]
    assert result["fallback_counts"] == json.loads(report.stdout)["fallback_counts"]
    assert "fallbacks" not in result

    activated = runner.invoke(
        app,
        [
            "static",
            "activate",
            "--generation",
            first_generation["generation_id"],
            "--offline",
        ],
        obj=context,
    )
    assert activated.exit_code == 0, activated.output
    assert (
        json.loads(activated.stdout)["generation_id"]
        == first_generation["generation_id"]
    )
    state = runner.invoke(app, ["static", "state"], obj=context)
    assert state.exit_code == 0, state.output
    assert (
        json.loads(state.stdout)["generation_id"] == first_generation["generation_id"]
    )


@pytest.mark.parametrize("command", ["import", "activate", "recover", "prune"])
def test_mutation_requires_explicit_offline_confirmation(
    tmp_path: Path, command: str
) -> None:
    """Do not open sources or initialize storage without downtime confirmation."""
    settings = get_settings(tmp_path)
    args = ["static", command]
    if command in ("activate", "prune"):
        args.extend(["--generation", "unknown"])
    with patch("pfmsoft.eve_argus.cli.static.open_release_source") as source:
        result = CliRunner().invoke(app, args, obj={SETTINGS_KEY: settings})
    assert result.exit_code != 0
    assert result.stdout == ""
    assert "--offline" in result.stderr
    source.assert_not_called()
    assert not StaticSettings.from_application(settings).root.exists()


def test_recover_reports_interrupted_attempts_offline(tmp_path: Path) -> None:
    """Expose recovery results without removing staged or unregistered data."""
    from pfmsoft.eve_argus.static import import_release
    from pfmsoft.eve_argus.static.database import open_database

    settings = get_settings(tmp_path)
    import_release(settings, source=_source())
    paths = StaticSettings.from_application(settings)
    paths.staging.mkdir(exist_ok=True)
    staged = paths.staging / "interrupted.sqlite"
    staged.write_text("staged", encoding="utf-8")
    with open_database(paths.catalog, read_only=False) as catalog:
        catalog.execute(
            "INSERT INTO import_reports (import_id, started_at, status) "
            "VALUES ('unfinished', '2026-01-01', 'in_progress')"
        )
    result = CliRunner().invoke(
        app, ["static", "recover", "--offline"], obj={SETTINGS_KEY: settings}
    )
    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)
    assert report["interrupted_import_ids"] == ["unfinished"]
    assert report["staging_entries"] == [str(staged)]
    assert "restart" in result.stderr.lower()
    assert staged.is_file()
    summary = CliRunner().invoke(
        app,
        ["static", "import-reports", "--summary", "--import-id", "unfinished"],
        obj={SETTINGS_KEY: settings},
    )
    assert summary.exit_code == 0, summary.output
    data = json.loads(summary.stdout)
    assert data["source_release_id"] is None
    assert data["fallback_counts"] == []
    detailed = CliRunner().invoke(
        app,
        ["static", "import-reports", "--import-id", "unfinished"],
        obj={SETTINGS_KEY: settings},
    )
    assert detailed.exit_code == 0, detailed.output
    assert json.loads(detailed.stdout)["source_release_id"] is None


def test_validate_reports_generation_without_activation(tmp_path: Path) -> None:
    """Validate an explicit retained generation and return its verified identity."""
    from pfmsoft.eve_argus.static import import_release

    settings = get_settings(tmp_path)
    first = import_release(settings, source=_source())
    second = import_release(settings, source=_source(name="Other"))
    before = first.database.read_bytes()
    runner = CliRunner()
    result = runner.invoke(
        app,
        ["static", "validate", "--generation", first.generation_id],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)
    assert report["generation_id"] == first.generation_id
    assert report["model_version"] == 6
    assert "blueprints" in report["datasets"]
    assert first.database.read_bytes() == before
    state = runner.invoke(app, ["static", "state"], obj={SETTINGS_KEY: settings})
    assert json.loads(state.stdout)["generation_id"] == second.generation_id


def test_prune_removes_only_selected_inactive_generation(tmp_path: Path) -> None:
    """Require downtime and expose the pruned generation and retained report."""
    from pfmsoft.eve_argus.static import import_release

    settings = get_settings(tmp_path)
    first = import_release(settings, source=_source())
    second = import_release(settings, source=_source())
    result = CliRunner().invoke(
        app,
        ["static", "prune", "--generation", first.generation_id, "--offline"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["generation_id"] == first.generation_id
    assert not first.database.exists()
    assert second.database.is_file()
    assert "restart" in result.stderr.lower()


@pytest.mark.parametrize(
    "arguments",
    [
        ("generations",),
        ("state",),
        ("import-reports",),
        ("import-reports", "--summary"),
    ],
)
def test_missing_catalog_reads_never_initialize(
    tmp_path: Path, arguments: tuple[str, ...]
) -> None:
    """Report missing catalog storage on stderr with no success-shaped output."""
    settings = get_settings(tmp_path)
    result = CliRunner().invoke(
        app, ["static", *arguments], obj={SETTINGS_KEY: settings}
    )
    assert result.exit_code != 0
    assert result.stdout == ""
    assert "Error:" in result.stderr
    assert not StaticSettings.from_application(settings).root.exists()


def test_supported_metadata_and_help_need_no_database(tmp_path: Path) -> None:
    """Expose packaged support metadata independently of source/catalog initialization."""
    settings = get_settings(tmp_path)
    runner = CliRunner()
    result = runner.invoke(app, ["static", "supported"], obj={SETTINGS_KEY: settings})
    assert result.exit_code == 0, result.output
    metadata = json.loads(result.stdout)
    assert metadata["release_id"] == "20261217T111834Z"
    assert metadata["build_number"] == 3857798
    assert metadata["datasets"] == list(SUPPORTED_DATASETS)
    help_result = runner.invoke(app, ["static", "import", "--help"])
    assert help_result.exit_code == 0, help_result.output
    assert "--offline" in help_result.stdout
    assert "--from" in help_result.stdout
    assert "restart" in help_result.stdout.lower()
    assert not StaticSettings.from_application(settings).root.exists()


def test_failed_import_preserves_report_and_reports_error(tmp_path: Path) -> None:
    """Retain failed import diagnostics while emitting no successful result."""
    settings = get_settings(tmp_path)
    source = _source()
    source.schema.side_effect = ValueError("Source schema is corrupt")
    with patch(
        "pfmsoft.eve_argus.cli.static.open_release_source",
        return_value=nullcontext(source),
    ):
        result = CliRunner().invoke(
            app, ["static", "import", "--offline"], obj={SETTINGS_KEY: settings}
        )
    assert result.exit_code != 0
    assert result.stdout == ""
    assert "Source schema is corrupt" in result.stderr
    reports = CliRunner().invoke(
        app, ["static", "import-reports"], obj={SETTINGS_KEY: settings}
    )
    assert reports.exit_code == 0, reports.output
    assert json.loads(reports.stdout)[0]["status"] == "failed"


def test_numeric_overflow_is_reported_as_cli_error(tmp_path: Path) -> None:
    """Show an oversized source number without emitting a successful result."""
    settings = get_settings(tmp_path)
    source = _source()
    records = source.records.side_effect

    def oversized(dataset: str) -> object:
        data = records(dataset)
        if dataset == "types":
            data[0]["volume"] = 10**400
        return data

    source.records.side_effect = oversized
    with patch(
        "pfmsoft.eve_argus.cli.static.open_release_source",
        return_value=nullcontext(source),
    ):
        result = CliRunner().invoke(
            app, ["static", "import", "--offline"], obj={SETTINGS_KEY: settings}
        )
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "Out-of-range numeric value in types" in result.stderr
    reports = CliRunner().invoke(
        app, ["static", "import-reports"], obj={SETTINGS_KEY: settings}
    )
    assert json.loads(reports.stdout)[0]["status"] == "failed"


@pytest.mark.parametrize(
    "outcome", ["no-changes", "matching", "changed", "missing-changelog"]
)
def test_schema_preflight_never_imports_or_initializes(
    tmp_path: Path, outcome: str
) -> None:
    """Expose changelog coverage and confirmed comparisons without publication."""
    settings = get_settings(tmp_path)
    source = _source()
    source.build_number += 1
    history = [{"afterBuildNumber": 2960198, "date": "2025-09-16", "tables": []}]
    if outcome in {"matching", "changed"}:
        history.append(
            {
                "afterBuildNumber": 3857798,
                "date": "2026-12-25",
                "tables": [{"table": "types", "fields": [{"field": "name"}]}],
            }
        )
    source.records.side_effect = None
    source.records.return_value = history
    if outcome == "missing-changelog":
        source.records.side_effect = DatasetNotFoundError("_schemaChangelog")
    if outcome == "changed":
        schemas = supported_schemas()
        schemas["types"]["new-field"] = {}
        source.schema.side_effect = schemas.__getitem__
    with (
        patch(
            "pfmsoft.eve_argus.cli.static.open_release_source",
            return_value=nullcontext(source),
        ),
        patch("pfmsoft.eve_argus.cli.static.import_release") as imported,
    ):
        result = CliRunner().invoke(
            app,
            [
                "static",
                "check-schema",
                "--release",
                source.release_id,
                "--indent",
                "-1",
            ],
            obj={SETTINGS_KEY: settings},
        )
    assert result.exit_code == (1 if outcome == "changed" else 0), result.output
    report = json.loads(result.stdout)
    assert report["candidate_release_id"] == source.release_id
    assert report["complete"] is True
    assert report["comparison"]["changed"] == (
        ["types"] if outcome == "changed" else []
    )
    if outcome == "missing-changelog":
        assert report["changelog_coverage"] == "unavailable"
        assert report["datasets_compared"] == list(SUPPORTED_DATASETS)
    elif outcome == "no-changes":
        assert report["datasets_compared"] == []
        assert "no schema changes recorded" in report["recommended_action"].lower()
    else:
        assert report["datasets_compared"] == ["types"]
    source.records.assert_called_once_with("_schemaChangelog")
    imported.assert_not_called()
    assert not StaticSettings.from_application(settings).root.exists()


@pytest.mark.parametrize("outcome", ["matching", "changed", "missing"])
def test_schema_preflight_can_compare_active_generation(
    tmp_path: Path, outcome: str
) -> None:
    """Compare every candidate schema without importing records or changing storage."""
    from pfmsoft.eve_argus.static import import_release

    settings = get_settings(tmp_path)
    active = import_release(settings, source=_source())
    source = _source()
    source.records.side_effect = None
    source.records.return_value = [
        {"afterBuildNumber": 2960198, "date": "2025-09-16", "tables": []}
    ]
    schemas = supported_schemas()
    if outcome == "changed":
        schemas["types"]["new-field"] = {}
    elif outcome == "missing":
        del schemas["types"]

    def schema(dataset: str) -> dict[str, object]:
        if dataset not in schemas:
            raise DatasetNotFoundError(dataset)
        return schemas[dataset]

    source.schema.side_effect = schema
    with (
        patch(
            "pfmsoft.eve_argus.cli.static.open_release_source",
            return_value=nullcontext(source),
        ),
        patch("pfmsoft.eve_argus.cli.static.import_release") as imported,
    ):
        result = CliRunner().invoke(
            app,
            ["static", "check-schema", "--against-active"],
            obj={SETTINGS_KEY: settings},
        )
    assert result.exit_code == (0 if outcome == "matching" else 1), result.output
    report = json.loads(result.stdout)
    assert report["baseline"]["datasets_compared"] == []
    assert report["active"]["generation_id"] == active.generation_id
    assert report["active"]["release_id"] == active.source_release_id
    assert report["active"]["comparison"]["changed"] == (
        ["types"] if outcome == "changed" else []
    )
    assert report["active"]["comparison"]["missing"] == (
        ["types"] if outcome == "missing" else []
    )
    assert source.schema.call_count == len(SUPPORTED_DATASETS)
    source.records.assert_called_once_with("_schemaChangelog")
    imported.assert_not_called()
    from pfmsoft.eve_argus.static import active_generation

    assert active_generation(settings).generation_id == active.generation_id


def test_active_schema_difference_is_diagnostic_not_an_import_blocker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Allow a baseline-supported import even when the optional comparison differs."""
    from pfmsoft.eve_argus.static import import_release, metadata

    settings = get_settings(tmp_path)
    old = import_release(settings, source=_source())
    source = _source()
    schemas = supported_schemas()
    schemas["types"]["$comment"] = "Updated supported schema"
    source.schema.side_effect = schemas.__getitem__
    records = source.records.side_effect

    def source_records(dataset: str) -> object:
        if dataset == "_schemaChangelog":
            return [{"afterBuildNumber": 2960198, "date": "2025-09-16", "tables": []}]
        return records(dataset)

    source.records.side_effect = source_records
    monkeypatch.setattr(metadata, "supported_schemas", lambda: schemas)
    runner = CliRunner()
    context = {SETTINGS_KEY: settings}
    with patch(
        "pfmsoft.eve_argus.cli.static.open_release_source",
        return_value=nullcontext(source),
    ):
        comparison = runner.invoke(
            app, ["static", "check-schema", "--against-active"], obj=context
        )
        imported = runner.invoke(app, ["static", "import", "--offline"], obj=context)
    assert comparison.exit_code == 1
    result = json.loads(comparison.stdout)
    assert result["active"]["generation_id"] == old.generation_id
    assert result["active"]["comparison"]["changed"] == ["types"]
    assert imported.exit_code == 0, imported.output
    assert json.loads(imported.stdout)["generation_id"] != old.generation_id
    assert old.database.is_file()


def test_schema_preflight_active_requires_existing_generation(tmp_path: Path) -> None:
    """Do not initialize storage when an active comparison cannot be made."""
    settings = get_settings(tmp_path)
    source = _source()
    source.records.side_effect = None
    source.records.return_value = []
    with patch(
        "pfmsoft.eve_argus.cli.static.open_release_source",
        return_value=nullcontext(source),
    ):
        result = CliRunner().invoke(
            app,
            ["static", "check-schema", "--against-active"],
            obj={SETTINGS_KEY: settings},
        )
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "catalog" in result.stderr.lower()
    assert not StaticSettings.from_application(settings).root.exists()


def test_schema_preflight_help_describes_active_comparison(tmp_path: Path) -> None:
    """Advertise the optional active-generation check without opening storage."""
    settings = get_settings(tmp_path)
    result = CliRunner().invoke(
        app, ["static", "check-schema", "--help"], obj={SETTINGS_KEY: settings}
    )
    assert result.exit_code == 0
    assert "--against-active" in result.stdout
    assert not StaticSettings.from_application(settings).root.exists()


def test_schema_preflight_active_propagates_source_errors(tmp_path: Path) -> None:
    """Source corruption fails explicitly instead of looking like a missing schema."""
    from pfmsoft.eve_argus.static import import_release

    settings = get_settings(tmp_path)
    import_release(settings, source=_source())
    source = _source()
    source.records.side_effect = None
    source.records.return_value = [
        {"afterBuildNumber": 2960198, "date": "2025-09-16", "tables": []}
    ]
    source.schema.side_effect = ValueError("Invalid source schema")
    with patch(
        "pfmsoft.eve_argus.cli.static.open_release_source",
        return_value=nullcontext(source),
    ):
        result = CliRunner().invoke(
            app,
            ["static", "check-schema", "--against-active"],
            obj={SETTINGS_KEY: settings},
        )
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "Invalid source schema" in result.stderr
