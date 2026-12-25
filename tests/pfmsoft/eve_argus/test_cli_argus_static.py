"""Tests for explicit offline commands over Argus-owned static databases."""

import csv
import gzip
import json
from collections.abc import Callable
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import pytest
from pfmsoft.eve_sd import SdeDatabase
from pfmsoft.eve_sd.errors import DatasetNotFoundError
from typer.testing import CliRunner

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.settings import SETTINGS_KEY, get_settings
from pfmsoft.eve_argus.static import SourceProgress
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


def _mock_downloads(
    monkeypatch: pytest.MonkeyPatch,
    releases: tuple[Path, ...],
    *,
    compressed: bool = True,
    short_dataset: str | None = None,
    truncated_gzip_attempts: int = 0,
) -> list[str]:
    from urllib.request import Request

    pending = iter(releases)
    selected = releases[0]
    requests: list[str] = []

    class Response(BytesIO):
        def __init__(self, content: bytes, url: str, *, truncate: bool) -> None:
            body = gzip.compress(content) if compressed else content
            super().__init__(body[:-8] if truncate else body)
            self.url = url
            self.headers = {"Content-Encoding": "gzip"} if compressed else {}
            self.length = len(body) + (
                100 if url.endswith(f"/{short_dataset}.jsonl") else 0
            )

        def read(self, size: int | None = -1, /) -> bytes:
            data = super().read(size)
            self.length -= len(data)
            return data

        def geturl(self) -> str:
            return self.url

    def open_url(request: Request, *, timeout: float) -> Response:
        nonlocal selected, truncated_gzip_attempts
        url = request.full_url
        requests.append(url)
        if url.endswith("/latest/"):
            selected = next(pending)
            path = selected / f"{selected.name}-manifest.json"
        elif url.endswith(".schema.json"):
            path = selected / "schemas" / url.rsplit("/", 1)[-1]
        else:
            path = selected / "data" / url.rsplit("/", 1)[-1]
        truncate = (
            compressed and url.endswith("/types.jsonl") and truncated_gzip_attempts > 0
        )
        if truncate:
            truncated_gzip_attempts -= 1
        return Response(path.read_bytes(), url, truncate=truncate)

    monkeypatch.setattr("pfmsoft.eve_argus.static.download.urlopen", open_url)
    return requests


@pytest.mark.parametrize(
    "command",
    [
        ("static", "init"),
        ("export", "types"),
        ("export", "market-groups"),
        ("fetch", "market-orders"),
        ("fetch", "market-history"),
        ("reports", "price-summaries"),
        ("reports", "history-summary"),
        ("reports", "planetary-operations"),
        ("reports", "hub-trades"),
        ("reports", "station-trades"),
        ("reports", "scrapmetal"),
        ("reports", "industry"),
        ("reports", "corporation-blueprints"),
        ("reports", "corporation-jobs"),
    ],
)
def test_static_source_options_are_available_across_commands(
    command: tuple[str, str],
) -> None:
    """Every migrating command lets users explicitly select either source."""
    result = CliRunner().invoke(app, [*command, "--help"])
    assert result.exit_code == 0, result.output
    assert "--argus-static" in result.output
    assert "--legacy-static" in result.output


@pytest.mark.parametrize(
    "command",
    [
        ("static", "init"),
        ("export", "types", "--to", "unused"),
        ("export", "market-groups", "--to", "unused"),
        ("fetch", "market-orders"),
        ("fetch", "market-history"),
        ("reports", "price-summaries", "--to", "unused"),
        ("reports", "history-summary", "--to", "unused"),
        ("reports", "planetary-operations", "--to", "unused"),
        ("reports", "hub-trades", "--to", "unused"),
        ("reports", "station-trades", "--to", "unused"),
        ("reports", "scrapmetal", "--to", "unused"),
        ("reports", "industry", "--to", "unused", "--system-id", "1"),
        ("reports", "corporation-blueprints", "--to", "unused"),
        ("reports", "corporation-jobs", "--to", "unused"),
    ],
)
@pytest.mark.parametrize(
    "flags",
    [
        ("--argus-static", "--legacy-static"),
        ("--legacy-static", "--argus-static"),
    ],
)
def test_static_source_options_reject_conflicts(
    command: tuple[str, ...], flags: tuple[str, str], tmp_path: Path
) -> None:
    """Reject contradictory source choices before touching either database."""
    settings = get_settings(tmp_path / "application")
    result = CliRunner().invoke(app, [*command, *flags], obj={SETTINGS_KEY: settings})
    assert result.exit_code == 2
    assert "--argus-static cannot be combined with --legacy-static" in result.output
    assert not settings.application_directory.exists()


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


def test_direct_download_checks_schemas_before_downloading_datasets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use one manifest, reject incompatible schemas, and retain the prior release."""
    from pfmsoft.eve_argus.static import list_import_reports, open_static_snapshot

    settings = get_settings(tmp_path / "application")
    first = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Original"
    )
    manifest_path = first / f"{first.name}-manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["tables"]["unusedDataset"] = {"otherFormat": {}}
    manifest_path.write_text(json.dumps(manifest))
    incompatible = _local_release(
        tmp_path,
        release="20261218T111834Z",
        build=3857799,
        name="Unsupported",
        incompatible=True,
    )
    requests = _mock_downloads(monkeypatch, (first, incompatible))
    monkeypatch.setattr(
        "pfmsoft.eve_argus.static.source.SdeDatabase.create",
        Mock(side_effect=AssertionError("Eve-SD database created")),
    )
    runner = CliRunner()
    args = ["static", "import", "--download", "--offline"]
    imported = runner.invoke(app, args, obj={SETTINGS_KEY: settings})
    assert imported.exit_code == 0, (imported.output, imported.exception)
    generation_id = json.loads(imported.stdout)["generation_id"]
    assert requests[0].endswith("/tranquility/latest/")
    assert all(url.endswith(".schema.json") for url in requests[1:11])
    assert len(requests) == 21
    requests.clear()
    rejected = runner.invoke(app, args, obj={SETTINGS_KEY: settings})
    assert rejected.exit_code == 1
    assert "types" in rejected.stderr
    assert "update Eve Argus" in rejected.stderr
    assert len(requests) == 11
    assert all(url.endswith(".schema.json") for url in requests[1:])
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == generation_id
        assert snapshot.type(34).name == "Original"
    assert len(list_import_reports(settings)) == 2
    assert not settings.eve_link_settings.eve_sd_settings.sde_database_file.exists()
    assert not settings.argus_dynamic_database.exists()


def test_direct_download_feeds_native_consumers_without_legacy_databases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use one downloaded release for exports and history selection."""
    from pfmsoft.eve_argus.application.market_history_selection import (
        HistorySelectionRequest,
        SelectionMode,
        prepare_history_selection,
    )

    settings = get_settings(tmp_path / "application")
    release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Tritanium"
    )
    (release / "data" / "mapRegions.jsonl").write_text(
        json.dumps(
            {
                "regionID": 100,
                "name": {"en": "Example"},
                "constellationIDs": [],
                "nebulaID": 1,
                "position": {"x": 0, "y": 0, "z": 0},
            }
        )
        + "\n"
    )
    _mock_downloads(monkeypatch, (release,))
    legacy = Mock(side_effect=AssertionError("Legacy source used"))
    monkeypatch.setattr("pfmsoft.eve_sd.SdeDatabase.open", legacy)
    monkeypatch.setattr("pfmsoft.eve_sd.SdeDatabase.create", legacy)

    runner = CliRunner()
    context = {SETTINGS_KEY: settings}
    imported = runner.invoke(
        app, ["static", "import", "--download", "--offline"], obj=context
    )
    assert imported.exit_code == 0, (imported.output, imported.exception)
    destination = tmp_path / "exports"
    for dataset in ("types", "market-groups"):
        result = runner.invoke(
            app,
            ["export", dataset, "--to", str(destination), "--quiet"],
            obj=context,
        )
        assert result.exit_code == 0, (result.output, result.exception)
    with (destination / f"types-release-{release.name}.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        rows = list(csv.DictReader(stream))
    assert [(row["typeID"], row["name"]) for row in rows] == [("34", "Tritanium")]
    groups = json.loads(
        (destination / f"market-groups-release-{release.name}.json").read_text()
    )
    assert groups["10"]["types"] == [34]
    selection = prepare_history_selection(
        settings,
        request=HistorySelectionRequest(
            region_ids=(100,), mode=SelectionMode.MARKET, include=frozenset({10})
        ),
    )
    assert selection.release_id == release.name
    assert selection.selected_ids == {34}
    legacy.assert_not_called()
    assert not settings.eve_link_settings.eve_sd_settings.sde_database_file.exists()
    assert not settings.argus_dynamic_database.exists()


def test_direct_download_invalid_record_keeps_active_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Report a malformed JSONL record and remove the temporary source."""
    from pfmsoft.eve_argus.static import (
        active_generation,
        import_release,
        list_import_reports,
    )

    settings = get_settings(tmp_path / "application")
    previous = import_release(settings, source=_source())
    release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Original"
    )
    (release / "data" / "types.jsonl").write_text('{"typeID":\n')
    _mock_downloads(monkeypatch, (release,))
    temporary_paths: list[Path] = []

    def temporary_directory(*, prefix: str) -> TemporaryDirectory[str]:
        directory = TemporaryDirectory(prefix=prefix, dir=tmp_path)
        temporary_paths.append(Path(directory.name))
        return directory

    monkeypatch.setattr(
        "pfmsoft.eve_argus.static.download.TemporaryDirectory", temporary_directory
    )
    result = CliRunner().invoke(
        app,
        ["static", "import", "--download", "--offline"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "types record at line 1" in result.stderr
    assert active_generation(settings).generation_id == previous.generation_id
    assert len(temporary_paths) == 1
    assert not temporary_paths[0].exists()
    assert any(report.status == "failed" for report in list_import_reports(settings))


@pytest.mark.parametrize("failure", ["url", "http-protocol"])
def test_direct_download_retries_failed_dataset_and_preserves_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    """A failed data transfer leaves a failed report and no partial generation."""
    from http.client import BadStatusLine
    from urllib.error import URLError
    from urllib.request import Request

    from pfmsoft.eve_argus.static import (
        active_generation,
        download,
        import_release,
        list_import_reports,
    )

    settings = get_settings(tmp_path / "application")
    previous = import_release(settings, source=_source())
    release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Original"
    )
    _mock_downloads(monkeypatch, (release,))
    original = download.urlopen
    attempts: list[str] = []

    def interrupted(request: Request, *, timeout: float) -> object:
        if request.full_url.endswith("/types.jsonl"):
            attempts.append(request.full_url)
            if failure == "http-protocol":
                raise BadStatusLine("network interrupted")
            raise URLError("network interrupted")
        return original(request, timeout=timeout)

    monkeypatch.setattr(download, "urlopen", interrupted)
    monkeypatch.setattr(download, "sleep", Mock())
    result = CliRunner().invoke(
        app,
        ["static", "import", "--download", "--offline"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "network interrupted" in result.stderr
    assert len(attempts) == 3
    assert active_generation(settings).generation_id == previous.generation_id
    assert any(report.status == "failed" for report in list_import_reports(settings))


def test_direct_download_recovers_from_http_protocol_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Retry a transient invalid HTTP response and publish a complete generation."""
    from http.client import BadStatusLine
    from urllib.request import Request

    from pfmsoft.eve_argus.static import download, open_static_snapshot

    settings = get_settings(tmp_path / "application")
    release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Downloaded"
    )
    _mock_downloads(monkeypatch, (release,))
    original = download.urlopen
    attempts = 0

    def interrupted(request: Request, *, timeout: float) -> object:
        nonlocal attempts
        if request.full_url.endswith("/types.jsonl"):
            attempts += 1
            if attempts == 1:
                raise BadStatusLine("network interrupted")
        return original(request, timeout=timeout)

    monkeypatch.setattr(download, "urlopen", interrupted)
    monkeypatch.setattr(download, "sleep", Mock())
    result = CliRunner().invoke(
        app,
        ["static", "import", "--download", "--offline"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 0, (result.output, result.exception)
    assert attempts == 2
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.type(34).name == "Downloaded"


def test_direct_download_does_not_retry_invalid_http_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Report an invalid URL once and retain the prior generation."""
    from http.client import InvalidURL
    from urllib.request import Request

    from pfmsoft.eve_argus.static import (
        active_generation,
        download,
        import_release,
        list_import_reports,
    )

    settings = get_settings(tmp_path / "application")
    previous = import_release(settings, source=_source())
    release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Original"
    )
    _mock_downloads(monkeypatch, (release,))
    original = download.urlopen
    attempts = 0

    def invalid_url(request: Request, *, timeout: float) -> object:
        nonlocal attempts
        if request.full_url.endswith("/types.jsonl"):
            attempts += 1
            raise InvalidURL("invalid host")
        return original(request, timeout=timeout)

    monkeypatch.setattr(download, "urlopen", invalid_url)
    result = CliRunner().invoke(
        app,
        ["static", "import", "--download", "--offline"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "Invalid HTTPS SDE URL" in result.stderr
    assert attempts == 1
    assert active_generation(settings).generation_id == previous.generation_id
    assert any(report.status == "failed" for report in list_import_reports(settings))


@pytest.mark.parametrize("compressed", [False, True])
def test_direct_download_rejects_short_http_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, compressed: bool
) -> None:
    """A valid JSONL prefix must not publish when HTTP reports a longer body."""
    from pfmsoft.eve_argus.static import active_generation, download, import_release

    settings = get_settings(tmp_path / "application")
    previous = import_release(settings, source=_source())
    release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Original"
    )
    requests = _mock_downloads(
        monkeypatch, (release,), compressed=compressed, short_dataset="types"
    )
    monkeypatch.setattr(download, "sleep", Mock())
    result = CliRunner().invoke(
        app,
        ["static", "import", "--download", "--offline"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "types.jsonl" in result.stderr
    assert "100 more expected" in result.stderr
    assert sum(url.endswith("/types.jsonl") for url in requests) == 3
    assert active_generation(settings).generation_id == previous.generation_id


@pytest.mark.parametrize("failures", [1, 3])
def test_direct_download_retries_truncated_gzip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failures: int
) -> None:
    """Retry incomplete gzip transfers and preserve the active release on failure."""
    from pfmsoft.eve_argus.static import (
        active_generation,
        download,
        import_release,
        open_static_snapshot,
    )

    settings = get_settings(tmp_path / "application")
    previous = import_release(settings, source=_source(name="Previous"))
    release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Downloaded"
    )
    requests = _mock_downloads(
        monkeypatch, (release,), truncated_gzip_attempts=failures
    )
    monkeypatch.setattr(download, "sleep", Mock())
    result = CliRunner().invoke(
        app,
        ["static", "import", "--download", "--offline"],
        obj={SETTINGS_KEY: settings},
    )
    assert sum(url.endswith("/types.jsonl") for url in requests) == min(failures + 1, 3)
    if failures < 3:
        assert result.exit_code == 0, (result.output, result.exception)
        with open_static_snapshot(settings) as snapshot:
            assert snapshot.type(34).name == "Downloaded"
    else:
        assert result.exit_code == 1
        assert "Invalid compressed SDE asset" in result.stderr
        assert active_generation(settings).generation_id == previous.generation_id


def test_direct_download_rejects_missing_manifest_dataset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject an incomplete manifest before opening an import."""
    settings = get_settings(tmp_path / "application")
    release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Original"
    )
    path = release / f"{release.name}-manifest.json"
    manifest = json.loads(path.read_text())
    del manifest["tables"]["types"]
    path.write_text(json.dumps(manifest))
    requests = _mock_downloads(monkeypatch, (release,), compressed=False)
    result = CliRunner().invoke(
        app,
        ["static", "import", "--download", "--offline"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "missing required datasets" in result.stderr
    assert "types" in result.stderr
    assert len(requests) == 1
    assert not StaticSettings.from_application(settings).catalog.exists()


def test_direct_source_closes_and_removes_temporary_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep downloaded files scoped to the source context."""
    from pfmsoft.eve_argus.static import download_release_source

    release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Original"
    )
    _mock_downloads(monkeypatch, (release,))
    paths: list[Path] = []

    def temporary_directory(*, prefix: str) -> TemporaryDirectory[str]:
        directory = TemporaryDirectory(prefix=prefix, dir=tmp_path)
        paths.append(Path(directory.name))
        return directory

    monkeypatch.setattr(
        "pfmsoft.eve_argus.static.download.TemporaryDirectory", temporary_directory
    )
    with download_release_source(tenant="tranquility") as source:
        assert source.schema("types") == supported_schemas()["types"]
        assert list(source.records("types"))[0]["typeID"] == 34
        assert paths[0].is_dir()
    assert not paths[0].exists()
    with pytest.raises(RuntimeError, match="closed"):
        source.schema("types")
    with pytest.raises(RuntimeError, match="closed"):
        list(source.records("types"))


def test_direct_source_emits_neutral_progress_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use the same progress event contract for downloaded and legacy sources."""
    from pfmsoft.eve_argus.static import download_release_source

    release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Original"
    )
    _mock_downloads(monkeypatch, (release,))
    events: list[SourceProgress] = []
    with download_release_source(
        tenant="tranquility", progress=events.append
    ) as source:
        source.schema("types")
    assert events == [
        SourceProgress(dataset="types", asset_type="schema", completed=1, total=20)
    ]


@pytest.mark.parametrize(
    ("attribute", "replacement"),
    [
        ("release_id", "another-release"),
        ("build_number", 999),
        ("tenant", "another-tenant"),
    ],
)
def test_direct_source_identity_is_pinned(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    attribute: str,
    replacement: str | int,
) -> None:
    """Keep downloaded assets and their release identity tied to one manifest."""
    from pfmsoft.eve_argus.static import download_release_source

    release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Original"
    )
    _mock_downloads(monkeypatch, (release,))
    with download_release_source(tenant="tranquility") as source:
        with pytest.raises(AttributeError):
            setattr(source, attribute, replacement)
        assert (source.release_id, source.build_number, source.tenant) == (
            "20261217T111834Z",
            3857798,
            "tranquility",
        )
        assert list(source.records("types"))[0]["typeID"] == 34


def test_direct_source_schema_cannot_mutate_cached_baseline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep caller modifications from changing later preflight or import reads."""
    from pfmsoft.eve_argus.static import (
        check_source_schema,
        download_release_source,
        import_release,
    )

    release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Original"
    )
    requests = _mock_downloads(monkeypatch, (release,))
    with download_release_source(tenant="tranquility") as source:
        schema = source.schema("types")
        properties = schema["properties"]
        assert isinstance(properties, dict)
        properties.clear()
        report = check_source_schema(source, use_changelog=False)
        assert report.comparison.compatible
        imported = import_release(get_settings(tmp_path / "application"), source=source)
        assert imported.source_release_id == release.name
    assert sum(url.endswith("/types.schema.json") for url in requests) == 1


def test_direct_source_reports_datasets_outside_its_subset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Allow default preflight when the source does not provide changelog records."""
    from pfmsoft.eve_argus.static import (
        SourceDatasetNotFoundError,
        check_source_schema,
        download_release_source,
    )

    release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Original"
    )
    requests = _mock_downloads(monkeypatch, (release,))
    with download_release_source(tenant="tranquility") as source:
        with pytest.raises(SourceDatasetNotFoundError, match="_schemaChangelog"):
            source.schema("_schemaChangelog")
        with pytest.raises(SourceDatasetNotFoundError, match="_schemaChangelog"):
            list(source.records("_schemaChangelog"))
        report = check_source_schema(source)
        assert report.changelog_coverage == "unavailable"
        assert report.comparison.compatible
    assert not any(url.endswith(".jsonl") for url in requests)


def test_direct_download_rejects_non_https_asset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Do not follow an unsafe asset URL from the manifest."""
    settings = get_settings(tmp_path / "application")
    release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Original"
    )
    path = release / f"{release.name}-manifest.json"
    manifest = json.loads(path.read_text())
    manifest["tables"]["marketGroups"]["jsonl"]["recordSchemaUrl"] = (
        "file:///etc/passwd"
    )
    path.write_text(json.dumps(manifest))
    requests = _mock_downloads(monkeypatch, (release,))
    result = CliRunner().invoke(
        app,
        ["static", "import", "--download", "--offline"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "Invalid HTTPS SDE URL" in result.stderr
    assert len(requests) == 1


def test_direct_download_rejects_corrupt_gzip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Report a corrupt compressed schema as a failed import."""
    from urllib.request import Request

    from pfmsoft.eve_argus.static import download, list_import_reports

    settings = get_settings(tmp_path / "application")
    release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Original"
    )
    _mock_downloads(monkeypatch, (release,))
    original = download.urlopen

    def corrupt(request: Request, *, timeout: float) -> object:
        response = original(request, timeout=timeout)
        if request.full_url.endswith("/marketGroups.schema.json"):
            assert isinstance(response, BytesIO)
            response.seek(0)
            response.truncate(3)
        return response

    monkeypatch.setattr(download, "urlopen", corrupt)
    result = CliRunner().invoke(
        app,
        ["static", "import", "--download", "--offline"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "Invalid compressed SDE asset" in result.stderr
    assert list_import_reports(settings)[0].status == "failed"


def test_download_import_keeps_active_generation_on_incompatible_source(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    run_without_legacy_static: Callable[..., None],
) -> None:
    """Download into temporary source storage without changing legacy databases."""
    settings = get_settings(tmp_path / "application")
    runner = CliRunner()
    context = {SETTINGS_KEY: settings}
    first = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Original"
    )
    run_without_legacy_static(
        """
import json
import sys
from pathlib import Path
from unittest.mock import patch
from typer.testing import CliRunner
from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.settings import SETTINGS_KEY, get_settings

settings = get_settings(Path(sys.argv[1]))
directory = Path(sys.argv[2])
def download(url, destination):
    if url.endswith("/latest/"):
        source = directory / f"{directory.name}-manifest.json"
    elif url.endswith(".schema.json"):
        source = directory / "schemas" / url.rsplit("/", 1)[-1]
    else:
        source = directory / "data" / url.rsplit("/", 1)[-1]
    destination.write_bytes(source.read_bytes())
with patch("pfmsoft.eve_argus.static.download._download", side_effect=download):
    result = CliRunner().invoke(
        app, ["static", "import", "--download", "--offline"],
        obj={SETTINGS_KEY: settings},
    )
assert result.exit_code == 0, (result.output, result.exception)
assert json.loads(result.stdout)["source_release_id"] == "20261217T111834Z"
assert not settings.argus_dynamic_database.exists()
assert not settings.eve_link_settings.eve_sd_settings.sde_database_file.exists()
""",
        str(tmp_path / "isolated"),
        str(first),
    )
    incompatible = _local_release(
        tmp_path,
        release="20261218T111834Z",
        build=3857799,
        name="Unsupported",
        incompatible=True,
    )
    compatible = _local_release(
        tmp_path, release="20261219T111834Z", build=3857800, name="Updated"
    )
    _mock_downloads(monkeypatch, (first, incompatible, compatible, first))
    temporary_paths: list[Path] = []

    def temporary_directory(*, prefix: str) -> TemporaryDirectory[str]:
        directory = TemporaryDirectory(prefix=prefix, dir=tmp_path)
        temporary_paths.append(Path(directory.name))
        return directory

    monkeypatch.setattr(
        "pfmsoft.eve_argus.static.download.TemporaryDirectory", temporary_directory
    )
    args = ["static", "import", "--download", "--offline"]

    imported = runner.invoke(app, args, obj=context)
    assert imported.exit_code == 0, (imported.output, imported.exception)
    first_result = json.loads(imported.stdout)
    original_database = Path(first_result["database"])
    original_contents = original_database.read_bytes()
    generation_id = first_result["generation_id"]
    rejected = runner.invoke(app, args, obj=context)
    assert rejected.exit_code == 1
    assert "types" in rejected.stderr
    assert "update Eve Argus" in rejected.stderr
    assert len(temporary_paths) == 2
    assert all(not path.exists() for path in temporary_paths)
    from pfmsoft.eve_argus.static import list_import_reports, open_static_snapshot

    assert len(list_import_reports(settings)) == 2
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == generation_id
        assert snapshot.type(34).name == "Original"
    updated = runner.invoke(app, args, obj=context)
    assert updated.exit_code == 0, (updated.output, updated.exception)
    updated_id = json.loads(updated.stdout)["generation_id"]
    assert updated_id != generation_id
    assert original_database.read_bytes() == original_contents
    assert len(temporary_paths) == 3
    assert all(not path.exists() for path in temporary_paths)
    assert len(list_import_reports(settings)) == 3

    monkeypatch.setattr(
        "pfmsoft.eve_argus.static.download.urlopen",
        Mock(side_effect=OSError("download interrupted")),
    )
    interrupted = runner.invoke(app, args, obj=context)
    assert interrupted.exit_code == 1
    assert "download interrupted" in interrupted.stderr
    assert len(temporary_paths) == 4
    assert all(not path.exists() for path in temporary_paths)
    assert len(list_import_reports(settings)) == 3

    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == updated_id
        assert snapshot.type(34).name == "Updated"
    assert not settings.eve_link_settings.eve_sd_settings.sde_database_file.exists()
    assert not settings.argus_dynamic_database.exists()


def test_download_import_uses_configured_tenant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bind the temporary source and imported generation to the configured tenant."""
    settings = get_settings(tmp_path / "application")
    link = settings.eve_link_settings
    settings = replace(
        settings,
        eve_link_settings=replace(
            link,
            eve_sd_settings=replace(link.eve_sd_settings, default_tenant="singularity"),
        ),
    )
    release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Original"
    )
    requests = _mock_downloads(monkeypatch, (release,), compressed=False)
    result = CliRunner().invoke(
        app,
        ["static", "import", "--download", "--offline"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 0, (result.output, result.exception)
    assert requests[0].endswith("/singularity/latest/")
    from pfmsoft.eve_argus.static import list_generations, open_static_snapshot

    assert list_generations(settings)[0].tenant == "singularity"
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.type(34).name == "Original"


def test_download_import_reports_activation_if_source_cleanup_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Do not imply that publication was rolled back after a cleanup failure."""
    from collections.abc import Generator

    from pfmsoft.eve_argus.static import active_generation
    from pfmsoft.eve_argus.static.download import download_release_source

    settings = get_settings(tmp_path / "application")
    release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Original"
    )
    _mock_downloads(monkeypatch, (release,))

    @contextmanager
    def failed_cleanup(
        *, tenant: str, progress: Callable[[SourceProgress], None]
    ) -> Generator[object]:
        with download_release_source(tenant=tenant, progress=progress) as selected:
            yield selected
        raise OSError("source cleanup failed")

    monkeypatch.setattr(
        "pfmsoft.eve_argus.cli.static.download_release_source", failed_cleanup
    )
    result = CliRunner().invoke(
        app,
        ["static", "import", "--download", "--offline"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    active = active_generation(settings)
    assert active.generation_id in result.stderr
    assert "active" in result.stderr.lower()
    assert "source cleanup failed" in result.stderr
    assert result.stdout == ""


def test_existing_source_import_reports_activation_if_cleanup_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Report the active generation if closing an existing source fails."""
    from collections.abc import Generator

    from pfmsoft.eve_argus.static import active_generation

    @contextmanager
    def failed_cleanup(
        _database: Path, *, release: str | None
    ) -> Generator[SdeReleaseSource]:
        yield _source()
        raise OSError("source close failed")

    settings = get_settings(tmp_path / "application")
    source_path = tmp_path / "source.sqlite"
    source_path.touch()
    monkeypatch.setattr(
        "pfmsoft.eve_argus.cli.static.open_release_source", failed_cleanup
    )
    result = CliRunner().invoke(
        app,
        ["static", "import", "--from", str(source_path), "--offline"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert active_generation(settings).generation_id in result.stderr
    assert "active" in result.stderr.lower()
    assert "source close failed" in result.stderr
    assert result.stdout == ""


def test_download_import_reports_import_and_cleanup_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep the original schema error visible when cleanup also fails."""
    from collections.abc import Generator

    from pfmsoft.eve_argus.static import active_generation, import_release
    from pfmsoft.eve_argus.static.download import download_release_source

    settings = get_settings(tmp_path / "application")
    previous = import_release(settings, source=_source())
    release = _local_release(
        tmp_path,
        release="20261218T111834Z",
        build=3857799,
        name="Unsupported",
        incompatible=True,
    )
    _mock_downloads(monkeypatch, (release,))

    @contextmanager
    def failed_cleanup(
        *, tenant: str, progress: Callable[[SourceProgress], None]
    ) -> Generator[object]:
        with download_release_source(tenant=tenant, progress=progress) as selected:
            try:
                yield selected
            finally:
                raise OSError("source cleanup failed")

    monkeypatch.setattr(
        "pfmsoft.eve_argus.cli.static.download_release_source", failed_cleanup
    )
    result = CliRunner().invoke(
        app,
        ["static", "import", "--download", "--offline"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "Unsupported static schemas" in result.stderr
    assert "types" in result.stderr
    assert "source cleanup failed" in result.stderr
    assert active_generation(settings).generation_id == previous.generation_id
    assert result.stdout == ""


def test_download_import_keeps_progress_out_of_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep acquisition progress on stderr while stdout contains one JSON result."""
    settings = get_settings(tmp_path / "application")
    release = _local_release(
        tmp_path, release="20261217T111834Z", build=3857798, name="Original"
    )
    _mock_downloads(monkeypatch, (release,))
    result = CliRunner().invoke(
        app,
        ["static", "import", "--download", "--offline"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 0, (result.output, result.exception)
    assert json.loads(result.stdout)["source_release_id"] == "20261217T111834Z"
    assert "[1/20] marketGroups (schema)" in result.stderr
    assert "[20/20] blueprints (jsonl)" in result.stderr


@pytest.mark.parametrize(
    ("options", "error"),
    [
        (["--download"], "--offline"),
        (["--download", "--offline", "--release", "old"], "--release"),
        (["--download", "--offline", "--from"], "--from"),
    ],
)
def test_download_import_rejects_ambiguous_options(
    tmp_path: Path, options: list[str], error: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject conflicting sources before downloading or initializing storage."""
    settings = get_settings(tmp_path)
    if options[-1] == "--from":
        source = tmp_path / "source.sqlite"
        source.touch()
        options = [*options, str(source)]
    download = Mock(side_effect=AssertionError("unexpected download"))
    monkeypatch.setattr(
        "pfmsoft.eve_argus.cli.static.download_release_source", download
    )
    result = CliRunner().invoke(
        app, ["static", "import", *options], obj={SETTINGS_KEY: settings}
    )
    assert result.exit_code == 1
    assert error in result.stderr
    download.assert_not_called()
    assert not StaticSettings.from_application(settings).root.exists()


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


@pytest.mark.parametrize("explicit", [False, True])
def test_initialize_argus_storage_offline_without_replacing_catalog(
    tmp_path: Path, explicit: bool
) -> None:
    """Create an empty Argus catalog and refuse to replace it on a second init."""
    settings = get_settings(tmp_path)
    paths = StaticSettings.from_application(settings)
    runner = CliRunner()
    args = [
        "static",
        "init",
        "--offline",
        *(["--argus-static"] if explicit else []),
    ]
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
    assert "Legacy init tenant" in result.stdout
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


def test_import_help_identifies_default_native_readers(tmp_path: Path) -> None:
    """Explain that supported commands read imported generations by default."""
    settings = get_settings(tmp_path)
    result = CliRunner().invoke(
        app, ["static", "import", "--help"], obj={SETTINGS_KEY: settings}
    )
    assert result.exit_code == 0
    assert "by default" in result.stdout
    assert "--download" in result.stdout
    assert "legacy" in result.stdout.lower()
    assert not StaticSettings.from_application(settings).root.exists()


@pytest.mark.parametrize(
    "options,expected",
    [
        ([], "--offline"),
        (["--argus-static"], "--offline"),
        (["--argus-static", "--offline", "--tenant", "tranquility"], "--tenant"),
        (["--legacy-static", "--offline"], "--legacy-static"),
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
        patch("pfmsoft.eve_argus.static.importer.import_release") as imported,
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


@pytest.mark.parametrize("incompatible", [False, True])
def test_download_schema_preflight_checks_only_supported_schemas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, incompatible: bool
) -> None:
    """Compare the latest manifest's schemas without downloading dataset records."""
    settings = get_settings(tmp_path / "application")
    release = _local_release(
        tmp_path,
        release="20261217T111834Z",
        build=3857798,
        name="Original",
        incompatible=incompatible,
    )
    requests = _mock_downloads(monkeypatch, (release,))
    result = CliRunner().invoke(
        app,
        ["static", "check-schema", "--download"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == (1 if incompatible else 0), result.output
    report = json.loads(result.stdout)
    assert report["candidate_release_id"] == release.name
    assert report["changelog_coverage"] == "not-checked"
    assert report["datasets_compared"] == list(SUPPORTED_DATASETS)
    assert report["comparison"]["changed"] == (["types"] if incompatible else [])
    assert len(requests) == 1 + len(SUPPORTED_DATASETS)
    assert all(url.endswith(".schema.json") for url in requests[1:])
    assert not StaticSettings.from_application(settings).root.exists()
    assert not settings.eve_link_settings.eve_sd_settings.sde_database_file.exists()


@pytest.mark.parametrize("option", ["--from", "--release"])
def test_download_schema_preflight_rejects_other_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, option: str
) -> None:
    """Do not open any source when remote and existing-source options conflict."""
    settings = get_settings(tmp_path / "application")
    source = tmp_path / "source.sqlite"
    source.touch()
    download = Mock(side_effect=AssertionError("unexpected download"))
    monkeypatch.setattr(
        "pfmsoft.eve_argus.cli.static.download_release_source", download
    )
    result = CliRunner().invoke(
        app,
        [
            "static",
            "check-schema",
            "--download",
            option,
            str(source) if option == "--from" else "older",
        ],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "--download" in result.stderr
    download.assert_not_called()
    assert not StaticSettings.from_application(settings).root.exists()


@pytest.mark.parametrize("incompatible", [False, True])
def test_download_schema_preflight_compares_active_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, incompatible: bool
) -> None:
    """Compare one remote schema set with both the baseline and active generation."""
    from pfmsoft.eve_argus.static import active_generation, import_release

    settings = get_settings(tmp_path / "application")
    active = import_release(settings, source=_source())
    release = _local_release(
        tmp_path,
        release="20261217T111834Z",
        build=3857798,
        name="Original",
        incompatible=incompatible,
    )
    requests = _mock_downloads(monkeypatch, (release,))
    result = CliRunner().invoke(
        app,
        ["static", "check-schema", "--download", "--against-active"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == (1 if incompatible else 0), result.output
    report = json.loads(result.stdout)
    assert report["baseline"]["datasets_compared"] == list(SUPPORTED_DATASETS)
    assert report["active"]["generation_id"] == active.generation_id
    assert report["active"]["comparison"]["changed"] == (
        ["types"] if incompatible else []
    )
    assert len(requests) == 1 + len(SUPPORTED_DATASETS)
    assert active_generation(settings).generation_id == active.generation_id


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
        patch("pfmsoft.eve_argus.static.importer.import_release") as imported,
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
    assert "--download" in result.stdout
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
