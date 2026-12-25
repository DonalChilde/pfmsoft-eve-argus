"""Tests for the Argus-managed eve-sd database CLI."""

import csv
import json
import sqlite3
from contextlib import closing, nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from pfmsoft.eve_sd import SdeDatabase
from typer.testing import CliRunner, Result

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.eve_sde_msgspec import converters
from pfmsoft.eve_argus.settings import (
    SETTINGS_KEY,
    EveArgusSettings,
    get_settings,
    initialize_settings,
)
from pfmsoft.eve_argus.static.derived_market_groups import DerivedMarketGroup
from pfmsoft.eve_argus.static.snapshot import open_snapshot


@pytest.fixture
def settings(tmp_path: Path) -> EveArgusSettings:
    """Provide an isolated Argus application directory."""
    return initialize_settings(get_settings(tmp_path))


def _invoke(settings: EveArgusSettings, *args: str) -> Result:
    return CliRunner().invoke(app, ["static", *args], obj={SETTINGS_KEY: settings})


def _market_groups(
    settings: EveArgusSettings, release_id: str
) -> dict[int, DerivedMarketGroup]:
    with open_snapshot(settings) as snapshot:
        assert snapshot.release_id == release_id
        return snapshot.market_groups()


def _release(root: Path, *, day: int, group_name: str, invalid: bool = False) -> Path:
    release_id = f"202601{day:02d}T000000Z"
    directory = root / release_id
    (directory / "data").mkdir(parents=True)
    (directory / "schemas").mkdir()
    tables = {}
    records: tuple[tuple[str, str, dict[str, object]], ...] = (
        (
            "marketGroups",
            "marketGroupID",
            {
                "marketGroupID": 1,
                "name": {"en": group_name},
                "hasTypes": "invalid" if invalid else True,
            },
        ),
        (
            "types",
            "typeID",
            {
                "typeID": 34,
                "groupID": 1,
                "name": {"en": "Tritanium"},
                "marketGroupID": 1,
                "published": True,
            },
        ),
    )
    for dataset, key, record in records:
        tables[dataset] = {
            "version": release_id,
            "jsonl": {
                "url": f"https://example.invalid/{dataset}.jsonl",
                "recordSchemaUrl": f"https://example.invalid/{dataset}.schema.json",
            },
        }
        properties = {key: {"type": "integer"}}
        if dataset == "types":
            properties["published"] = {"type": "boolean"}
        (directory / "schemas" / f"{dataset}.schema.json").write_text(
            json.dumps({"x-sde-key": key, "properties": properties})
        )
        (directory / "data" / f"{dataset}.jsonl").write_text(json.dumps(record) + "\n")
    (directory / f"{release_id}-manifest.json").write_text(
        json.dumps(
            {
                "release": release_id,
                "buildNumber": 5,
                "releaseDate": f"2026-01-{day:02d}T00:00:00Z",
                "tables": tables,
            }
        )
    )
    return directory


def test_static_application_lifecycle(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Create, sync, roll back and reset without CLI output."""
    from pfmsoft.eve_argus.application.static import (
        create_static,
        list_static_releases,
        reset_static,
        rollback_static,
        sync_static,
    )

    first = _release(tmp_path, day=1, group_name="Old")
    second = _release(tmp_path, day=2, group_name="New")
    created = create_static(
        settings, tenant="tranquility", source=lambda _: nullcontext(first)
    )
    assert created.release_id == first.name
    result = sync_static(settings, source=lambda _: nullcontext(second))
    assert result.release_id == second.name
    assert [entry.release_id for entry in list_static_releases(settings)] == [
        second.name,
        first.name,
    ]
    rollback_static(settings, release=first.name)
    with open_snapshot(settings) as snapshot:
        assert snapshot.release_id == first.name
        assert snapshot.market_groups()[1].path_names == ("Old",)
        assert snapshot.market_group_paths() == {1: ((1,), ("Old",))}
    reset_static(settings, source=lambda _: nullcontext(second))
    with open_snapshot(settings) as snapshot:
        assert snapshot.release_id == second.name
        assert snapshot.market_groups()[1].path_names == ("New",)
        assert snapshot.market_group_paths() == {1: ((1,), ("New",))}


def test_static_application_adapts_legacy_progress_events(
    settings: EveArgusSettings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Expose source-neutral progress while Eve-SD operations remain adapters."""
    from pfmsoft.eve_sd.models import DownloadProgress

    from pfmsoft.eve_argus.application.static import create_static
    from pfmsoft.eve_argus.static import SourceProgress

    database = Mock()
    database.path = tmp_path / "static.sqlite"
    database.tenant = "tranquility"
    database.get_release.return_value.release_id = "release"
    event = DownloadProgress(dataset="types", asset_type="schema", completed=1, total=2)

    def create(*_args: object, **kwargs: object) -> nullcontext[Mock]:
        progress = kwargs["progress"]
        assert callable(progress)
        progress(event)
        return nullcontext(database)

    monkeypatch.setattr(
        "pfmsoft.eve_argus.application.static.SdeDatabase.create", create
    )
    monkeypatch.setattr(
        "pfmsoft.eve_argus.application.static.rebuild_market_groups", Mock()
    )
    events: list[SourceProgress] = []
    result = create_static(
        settings,
        tenant="tranquility",
        source=lambda _: nullcontext(tmp_path / "source"),
        progress=events.append,
    )
    assert result.release_id == "release"
    assert events == [
        SourceProgress(dataset="types", asset_type="schema", completed=1, total=2)
    ]


def test_static_application_reports_published_release_on_rebuild_failure(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Surface partial publication without implying the previous release survived."""
    from pfmsoft.eve_argus.application.static import create_static, sync_static

    first = _release(tmp_path, day=1, group_name="Old")
    broken = _release(tmp_path, day=2, group_name="Bad", invalid=True)
    create_static(settings, tenant="tranquility", source=lambda _: nullcontext(first))
    with pytest.raises(ValueError, match=rf"now at release {broken.name}"):
        sync_static(settings, source=lambda _: nullcontext(broken))


@pytest.mark.parametrize("download", [False, True])
def test_static_cli_source_and_progress(
    settings: EveArgusSettings, tmp_path: Path, download: bool
) -> None:
    """Keep local warnings, owned clients, progress, and JSON on their streams."""
    from pfmsoft.eve_argus.application.static import StaticReleaseInfo
    from pfmsoft.eve_argus.static import SourceProgress

    source = tmp_path / "source"
    source.mkdir()
    client = Mock()
    client.__enter__ = Mock(return_value=client)
    client.__exit__ = Mock(return_value=False)

    def create(*_args: object, **kwargs: object) -> StaticReleaseInfo:
        factory = kwargs["source"]
        progress = kwargs["progress"]
        assert callable(factory) and callable(progress)
        with factory("tranquility") as selected:
            assert selected == (client if download else source)
        progress(
            SourceProgress(dataset="types", asset_type="schema", completed=1, total=2)
        )
        return StaticReleaseInfo(
            database="db", tenant="tranquility", release_id="release"
        )

    with (
        patch("pfmsoft.eve_argus.cli.static.SdeClient", return_value=client),
        patch("pfmsoft.eve_argus.application.static.create_static", side_effect=create),
    ):
        args = ("--download",) if download else ("--from", str(source))
        result = _invoke(settings, "create", *args, "--indent", "-1")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["release_id"] == "release"
    assert "[1/2] types (schema)" in result.stderr
    assert ("tenant cannot be verified" in result.stderr) is not download
    if download:
        client.__exit__.assert_called_once()


def test_init_creates_empty_legacy_database(settings: EveArgusSettings) -> None:
    """Initialize the fixed legacy database path with the selected tenant."""
    result = _invoke(
        settings,
        "init",
        "--tenant",
        "test-tenant",
        "--legacy-static",
    )
    path = settings.eve_link_settings.eve_sd_settings.sde_database_file

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {"database": str(path), "tenant": "test-tenant"}
    with SdeDatabase.open(path) as database:
        assert database.tenant == "test-tenant"
        assert database.list_releases() == []


def test_init_does_not_replace_existing_database(settings: EveArgusSettings) -> None:
    """Refuse an existing target without changing it."""
    path = settings.eve_link_settings.eve_sd_settings.sde_database_file
    path.write_bytes(b"existing data")

    result = _invoke(settings, "init", "--legacy-static")

    assert result.exit_code != 0
    assert result.stdout == ""
    assert "Error:" in result.stderr
    assert path.read_bytes() == b"existing data"


def test_init_defaults_and_lists_empty_releases(settings: EveArgusSettings) -> None:
    """Use the eve-sd default tenant and return an empty release list."""
    init_result = _invoke(settings, "init", "--legacy-static")
    releases_result = _invoke(settings, "releases")

    assert init_result.exit_code == 0, init_result.output
    assert json.loads(init_result.stdout)["tenant"] == "tranquility"
    assert releases_result.exit_code == 0, releases_result.output
    assert json.loads(releases_result.stdout) == []


def test_init_uses_embedded_tenant(settings: EveArgusSettings) -> None:
    """Resolve the default tenant from the owned eve-sd configuration."""
    child = settings.eve_link_settings.eve_sd_settings
    (child.application_directory / "config.toml").write_text(
        'default_tenant = "test-tenant"\n', encoding="utf-8"
    )
    settings = get_settings(settings.application_directory)
    result = _invoke(settings, "init", "--legacy-static")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["tenant"] == "test-tenant"


def test_init_rejects_empty_tenant(settings: EveArgusSettings) -> None:
    """Report invalid tenants without creating a database."""
    result = _invoke(settings, "init", "--legacy-static", "--tenant", "")

    assert result.exit_code != 0
    assert result.stdout == ""
    assert "tenant" in result.stderr
    assert not (settings.eve_link_settings.eve_sd_settings.sde_database_file).exists()


def test_init_does_not_accept_an_arbitrary_database(settings: EveArgusSettings) -> None:
    """The Argus static commands cannot be redirected to another database."""
    other_path = settings.application_directory / "other.sqlite"
    result = _invoke(settings, "init", "--db", str(other_path))

    assert result.exit_code != 0
    assert not other_path.exists()
    assert not (settings.eve_link_settings.eve_sd_settings.sde_database_file).exists()


def test_releases_lists_retained_releases(settings: EveArgusSettings) -> None:
    """Show retained releases in order and identify the current release."""
    path = settings.eve_link_settings.eve_sd_settings.sde_database_file
    with SdeDatabase.init(path, tenant="tranquility") as database:
        with database.connection:
            database.connection.executemany(
                "INSERT INTO releases VALUES (?, ?, ?, ?, ?)",
                [
                    ("20260101T000000Z", 5, "2026-01-01T00:00:00Z", b"{}", "x"),
                    ("20260102T000000Z", 5, "2026-01-02T00:00:00Z", b"{}", "x"),
                ],
            )
            database.connection.execute(
                "UPDATE database_settings SET current_release_id = ?",
                ("20260101T000000Z",),
            )

    result = _invoke(settings, "releases", "--indent", "-1")

    assert result.exit_code == 0, result.output
    releases = json.loads(result.stdout)
    assert [entry["release_id"] for entry in releases] == [
        "20260102T000000Z",
        "20260101T000000Z",
    ]
    assert [entry["is_current"] for entry in releases] == [False, True]


def test_releases_missing_database_reports_error(settings: EveArgusSettings) -> None:
    """Do not create a database when listing a missing target."""
    path = settings.eve_link_settings.eve_sd_settings.sde_database_file

    result = _invoke(settings, "releases")

    assert result.exit_code != 0
    assert result.stdout == ""
    assert "does not exist" in result.stderr
    assert not path.exists()


def test_create_sync_and_rollback_rebuild_derived_data(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Keep the current release and derived market paths aligned."""
    first = _release(tmp_path, day=1, group_name="Old")
    second = _release(tmp_path, day=2, group_name="New")
    created = _invoke(settings, "create", "--from", str(first))
    assert created.exit_code == 0, created.output
    assert _market_groups(settings, first.name)[1].path_names == ("Old",)
    with closing(sqlite3.connect(settings.argus_dynamic_database)) as connection:
        with connection:
            connection.execute(
                "INSERT INTO response_metadata(received_at) VALUES (?)", ("existing",)
            )

    synced = _invoke(settings, "sync", "--from", str(second))
    assert synced.exit_code == 0, synced.output
    assert _market_groups(settings, second.name)[1].path_names == ("New",)
    with closing(sqlite3.connect(settings.argus_dynamic_database)) as connection:
        assert connection.execute(
            "SELECT received_at FROM response_metadata"
        ).fetchall() == [("existing",)]

    rolled_back = _invoke(settings, "rollback", "--release", first.name)
    assert rolled_back.exit_code == 0, rolled_back.output
    assert _market_groups(settings, first.name)[1].path_names == ("Old",)


def test_failed_rebuild_reports_current_release_and_allows_rollback(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Report a published incompatible release and require explicit recovery."""
    first = _release(tmp_path, day=1, group_name="Old")
    broken = _release(tmp_path, day=2, group_name="Bad", invalid=True)
    assert _invoke(settings, "create", "--from", str(first)).exit_code == 0

    result = _invoke(settings, "sync", "--from", str(broken))

    assert result.exit_code != 0
    assert result.stdout == ""
    assert broken.name in result.stderr
    assert "marketGroups" in result.stderr
    assert "latest SDE release" in result.stderr
    with SdeDatabase.open(
        settings.eve_link_settings.eve_sd_settings.sde_database_file
    ) as db:
        assert db.get_release().release_id == broken.name
    with closing(sqlite3.connect(settings.argus_dynamic_database)) as connection:
        assert connection.execute(
            "SELECT release_id FROM sde_market_groups_state"
        ).fetchone() == (first.name,)
    assert _invoke(settings, "rollback", "--release", first.name).exit_code == 0
    assert _market_groups(settings, first.name)[1].path_names == ("Old",)


@pytest.mark.parametrize("download", [False, True])
def test_reset_replaces_database_from_chosen_source(
    settings: EveArgusSettings, tmp_path: Path, *, download: bool
) -> None:
    """Reset from a local release or a mocked download."""
    first = _release(tmp_path, day=1, group_name="Old")
    second = _release(tmp_path, day=2, group_name="New")
    assert _invoke(settings, "create", "--from", str(first)).exit_code == 0

    if download:
        with patch(
            "pfmsoft.eve_argus.cli.static.release_source",
            return_value=nullcontext(second),
        ):
            result = _invoke(settings, "reset", "--download")
    else:
        result = _invoke(settings, "reset", "--from", str(second))

    assert result.exit_code == 0, result.output
    with SdeDatabase.open(
        settings.eve_link_settings.eve_sd_settings.sde_database_file
    ) as db:
        assert db.get_release().release_id == second.name
    assert _market_groups(settings, second.name)[1].path_names == ("New",)


def test_failed_reset_preserves_static_and_derived_data(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """A validation failure before replacement leaves the old release usable."""
    first = _release(tmp_path, day=1, group_name="Old")
    broken = _release(tmp_path, day=2, group_name="Bad", invalid=True)
    assert _invoke(settings, "create", "--from", str(first)).exit_code == 0

    result = _invoke(settings, "reset", "--from", str(broken))

    assert result.exit_code != 0
    assert result.stdout == ""
    assert "marketGroups" in result.stderr
    with SdeDatabase.open(
        settings.eve_link_settings.eve_sd_settings.sde_database_file
    ) as db:
        assert db.get_release().release_id == first.name
    assert _market_groups(settings, first.name)[1].path_names == ("Old",)


@pytest.mark.parametrize("command", ["create", "reset"])
def test_requires_exactly_one_seed_source(
    settings: EveArgusSettings, tmp_path: Path, command: str
) -> None:
    """Reject missing or conflicting sources without creating a database."""
    source = _release(tmp_path, day=1, group_name="Old")
    for args in ((), ("--download", "--from", str(source))):
        result = _invoke(settings, command, *args)
        assert result.exit_code != 0
        assert result.stdout == ""
        assert "exactly one" in result.stderr
    assert not (settings.eve_link_settings.eve_sd_settings.sde_database_file).exists()


def test_sync_initializes_derived_data_after_init(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Populate an empty database and its derived cache through sync."""
    source = _release(tmp_path, day=1, group_name="Old")
    assert _invoke(settings, "init", "--legacy-static").exit_code == 0

    result = _invoke(settings, "sync", "--from", str(source))

    assert result.exit_code == 0, result.output
    assert _market_groups(settings, source.name)[1].path_names == ("Old",)


def test_reset_same_release_does_not_rebuild(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Replacing a database with the same release keeps its derived data."""
    source = _release(tmp_path, day=1, group_name="Old")
    assert _invoke(settings, "create", "--from", str(source)).exit_code == 0

    with patch(
        "pfmsoft.eve_argus.static.derived_market_groups.store_market_groups",
        side_effect=AssertionError("unexpected rebuild"),
    ):
        result = _invoke(settings, "reset", "--from", str(source))

    assert result.exit_code == 0, result.output


@pytest.mark.parametrize(
    ("dataset", "damage"),
    [
        ("marketGroups", "invalid"),
        ("marketGroups", "changed"),
        ("types", "invalid"),
        ("types", "changed"),
    ],
)
def test_reset_same_release_validates_staged_data(
    settings: EveArgusSettings, tmp_path: Path, *, dataset: str, damage: str
) -> None:
    """Reject invalid records and changed derived paths for an unchanged release."""
    source = _release(tmp_path, day=1, group_name="Old")
    assert _invoke(settings, "create", "--from", str(source)).exit_code == 0
    if dataset == "marketGroups":
        record = {
            "marketGroupID": 1,
            "name": {"en": "Changed" if damage == "changed" else "Old"},
            "hasTypes": "invalid" if damage == "invalid" else True,
        }
    else:
        record = {
            "typeID": 34,
            "groupID": "invalid" if damage == "invalid" else 1,
            "name": {"en": "Tritanium"},
            "marketGroupID": 1,
            "published": False if damage == "changed" else True,
        }
    (source / "data" / f"{dataset}.jsonl").write_text(json.dumps(record) + "\n")

    result = _invoke(settings, "reset", "--from", str(source))

    assert result.exit_code != 0
    assert result.stdout == ""
    assert source.name in result.stderr
    expected_dataset = dataset if damage == "invalid" else "marketGroups"
    assert expected_dataset in result.stderr
    with open_snapshot(settings) as snapshot:
        assert (
            snapshot.records("marketGroups", converter=converters.marketGroups)[0][
                1
            ].name.en
            == "Old"
        )
        assert snapshot.market_groups()[1].path_names == ("Old",)


@pytest.mark.parametrize("failure", ["sidecar", "replacement", "source"])
def test_reset_failure_preserves_existing_database(
    settings: EveArgusSettings, tmp_path: Path, failure: str
) -> None:
    """Sidecar, replacement, and source errors preserve the old cache."""
    first = _release(tmp_path, day=1, group_name="Old")
    second = _release(tmp_path, day=2, group_name="New")
    assert _invoke(settings, "create", "--from", str(first)).exit_code == 0
    path = settings.eve_link_settings.eve_sd_settings.sde_database_file
    if failure == "sidecar":
        path.with_name(path.name + "-wal").write_bytes(b"active")
    if failure == "source":
        second = tmp_path / "missing"

    with patch(
        "pfmsoft.eve_argus.application.static.os.replace",
        side_effect=OSError("replacement failed") if failure == "replacement" else None,
    ) as replace:
        if failure != "replacement":
            replace.side_effect = AssertionError("replacement should not be reached")
        result = _invoke(settings, "reset", "--from", str(second))

    assert result.exit_code != 0
    assert result.stdout == ""
    assert (
        "sidecar"
        if failure == "sidecar"
        else "replacement failed"
        if failure == "replacement"
        else "missing"
    ) in result.stderr
    assert _market_groups(settings, first.name)[1].path_names == ("Old",)
    if failure != "sidecar":
        with SdeDatabase.open(path) as database:
            assert database.get_release().release_id == first.name


def test_static_read_refuses_locked_dynamic_database(
    settings: EveArgusSettings,
) -> None:
    """Serialize static CLI readers with release-changing operations."""
    assert _invoke(settings, "init", "--legacy-static").exit_code == 0

    with closing(sqlite3.connect(settings.argus_dynamic_database)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        result = _invoke(settings, "releases")
        connection.rollback()

    assert result.exit_code != 0
    assert result.stdout == ""
    assert "locked" in result.stderr


def test_failed_sync_keeps_existing_release(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """A failed eve-sd import leaves both databases on the previous release."""
    first = _release(tmp_path, day=1, group_name="Old")
    broken = _release(tmp_path, day=2, group_name="New")
    (broken / "data" / "types.jsonl").write_text("not JSON\n")
    assert _invoke(settings, "create", "--from", str(first)).exit_code == 0

    result = _invoke(settings, "sync", "--from", str(broken))

    assert result.exit_code != 0
    assert result.stdout == ""
    with SdeDatabase.open(
        settings.eve_link_settings.eve_sd_settings.sde_database_file
    ) as db:
        assert db.get_release().release_id == first.name
    assert _market_groups(settings, first.name)[1].path_names == ("Old",)


def test_snapshot_reads_validated_records_and_matching_cache(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Resolve the current release once for records and derived relationships."""
    source = _release(tmp_path, day=1, group_name="Old")
    assert _invoke(settings, "create", "--from", str(source)).exit_code == 0

    with open_snapshot(settings) as snapshot:
        assert snapshot.release_id == source.name
        records = snapshot.records("marketGroups", converter=converters.marketGroups)
        assert records[0][1].name.en == "Old"
        assert snapshot.market_groups()[1].type_ids == (34,)


def test_snapshot_blocks_reset_until_reader_closes(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """An Argus reader keeps its database stable while a reset is attempted."""
    first = _release(tmp_path, day=1, group_name="Old")
    second = _release(tmp_path, day=2, group_name="New")
    assert _invoke(settings, "create", "--from", str(first)).exit_code == 0

    with open_snapshot(settings) as snapshot:
        result = _invoke(settings, "reset", "--from", str(second))
        assert result.exit_code != 0
        assert "locked" in result.stderr
        assert (
            snapshot.records("marketGroups", converter=converters.marketGroups)[0][
                1
            ].name.en
            == "Old"
        )
        assert snapshot.market_groups()[1].path_names == ("Old",)

    assert _invoke(settings, "reset", "--from", str(second)).exit_code == 0
    with open_snapshot(settings) as snapshot:
        assert snapshot.release_id == second.name
        assert snapshot.market_groups()[1].path_names == ("New",)


def test_snapshot_rejects_stale_cache_and_identifies_invalid_dataset(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Do not mix stale derived data with an incompatible current release."""
    first = _release(tmp_path, day=1, group_name="Old")
    broken = _release(tmp_path, day=2, group_name="Bad", invalid=True)
    assert _invoke(settings, "create", "--from", str(first)).exit_code == 0
    assert _invoke(settings, "sync", "--from", str(broken)).exit_code != 0

    with open_snapshot(settings) as snapshot:
        with pytest.raises(ValueError, match=f"{first.name}.*{broken.name}"):
            snapshot.market_groups()
        with pytest.raises(ValueError, match="latest SDE release"):
            snapshot.records("marketGroups", converter=converters.marketGroups)
        assert snapshot.records("types", converter=converters.types)[0][1].typeID == 34


def test_snapshot_does_not_create_missing_databases(
    settings: EveArgusSettings,
) -> None:
    """Fail explicitly when the dynamic database is absent."""
    with pytest.raises(FileNotFoundError, match="dynamic"):
        with open_snapshot(settings):
            pytest.fail("A missing database must not open")
    assert not settings.argus_dynamic_database.exists()


def test_snapshot_rolls_back_dynamic_writes_and_releases_lock_on_error(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """A failed operation cannot leave dynamic writes or a lock behind."""
    first = _release(tmp_path, day=1, group_name="Old")
    second = _release(tmp_path, day=2, group_name="New")
    assert _invoke(settings, "create", "--from", str(first)).exit_code == 0

    with pytest.raises(RuntimeError, match="operation failed"):
        with open_snapshot(settings) as snapshot:
            snapshot.dynamic_connection.execute(
                "INSERT INTO response_metadata(received_at) VALUES (?)", ("transient",)
            )
            raise RuntimeError("operation failed")

    with closing(sqlite3.connect(settings.argus_dynamic_database)) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM response_metadata"
        ).fetchone() == (0,)
    assert _invoke(settings, "sync", "--from", str(second)).exit_code == 0


def test_snapshot_commits_dynamic_writes_on_success(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Writes made through the snapshot participate in its transaction."""
    source = _release(tmp_path, day=1, group_name="Old")
    assert _invoke(settings, "create", "--from", str(source)).exit_code == 0

    with open_snapshot(settings) as snapshot:
        snapshot.dynamic_connection.execute(
            "INSERT INTO response_metadata(received_at) VALUES (?)", ("saved",)
        )

    with closing(sqlite3.connect(settings.argus_dynamic_database)) as connection:
        assert connection.execute(
            "SELECT received_at FROM response_metadata"
        ).fetchall() == [("saved",)]


def test_market_group_export_uses_current_release_and_derived_data(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Export releases with distinct filenames even when builds match."""
    first = _release(tmp_path, day=1, group_name="Old")
    second = _release(tmp_path, day=2, group_name="New")
    assert _invoke(settings, "create", "--from", str(first)).exit_code == 0
    assert _invoke(settings, "sync", "--from", str(second)).exit_code == 0
    destination = tmp_path / "output"
    database = settings.eve_link_settings.eve_sd_settings.sde_database_file
    before = database.read_bytes()

    def export() -> Result:
        return CliRunner().invoke(
            app,
            [
                "export",
                "market-groups",
                "--legacy-static",
                "--to",
                str(destination),
                "--quiet",
            ],
            obj={SETTINGS_KEY: settings},
        )

    result = export()
    assert result.exit_code == 0, result.output
    data = json.loads(
        (destination / f"market-groups-release-{second.name}.json").read_text()
    )
    assert data["1"]["name"] == "New"
    assert data["1"]["str_path"] == ["New"]
    assert data["1"]["types"] == [34]
    with (destination / f"market-groups-release-{second.name}.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        rows = list(csv.DictReader(stream))
    assert rows[0]["market_group_id"] == "1"
    assert rows[0]["str_path"] == "New"
    assert json.loads(rows[0]["types"]) == [34]
    assert database.read_bytes() == before

    assert _invoke(settings, "rollback", "--release", first.name).exit_code == 0
    result = export()
    assert result.exit_code == 0, result.output
    assert (
        json.loads(
            (destination / f"market-groups-release-{first.name}.json").read_text()
        )["1"]["name"]
        == "Old"
    )
    assert len(list(destination.iterdir())) == 4


def test_market_group_export_refuses_stale_cache_without_writing(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Report a stale cache after an incompatible release without output files."""
    first = _release(tmp_path, day=1, group_name="Old")
    broken = _release(tmp_path, day=2, group_name="Bad", invalid=True)
    assert _invoke(settings, "create", "--from", str(first)).exit_code == 0
    assert _invoke(settings, "sync", "--from", str(broken)).exit_code != 0
    destination = tmp_path / "output"

    result = CliRunner().invoke(
        app,
        [
            "export",
            "market-groups",
            "--legacy-static",
            "--to",
            str(destination),
            "--quiet",
        ],
        obj={SETTINGS_KEY: settings},
    )

    assert result.exit_code != 0
    assert result.stdout == ""
    assert broken.name in result.stderr
    assert not destination.exists()


def _types_release(
    root: Path,
    *,
    missing_group: bool = False,
    missing_category: bool = False,
    missing_optional: str | None = None,
) -> Path:
    directory = _release(root, day=1, group_name="Ships")
    manifest_path = directory / f"{directory.name}-manifest.json"
    manifest = json.loads(manifest_path.read_text())
    datasets: dict[str, tuple[str, list[dict[str, object]]]] = {
        "groups": (
            "groupID",
            [
                {
                    "groupID": 2 if missing_group else 1,
                    "categoryID": 7 if missing_category else 6,
                    "name": {"en": "Frigates"},
                    "published": False,
                }
            ],
        ),
        "categories": (
            "categoryID",
            [{"categoryID": 6, "name": {"en": "Ships"}, "published": True}],
        ),
        "metaGroups": (
            "metaGroupID",
            [{"metaGroupID": 2, "name": {"en": "Tech II"}}],
        ),
    }
    for dataset, (key, records) in datasets.items():
        manifest["tables"][dataset] = {
            "version": directory.name,
            "jsonl": {
                "url": f"https://example.invalid/{dataset}.jsonl",
                "recordSchemaUrl": f"https://example.invalid/{dataset}.schema.json",
            },
        }
        (directory / "schemas" / f"{dataset}.schema.json").write_text(
            json.dumps({"x-sde-key": key, "properties": {key: {"type": "integer"}}})
        )
        (directory / "data" / f"{dataset}.jsonl").write_text(
            "".join(json.dumps(record) + "\n" for record in records)
        )
    type_records: list[dict[str, object]] = [
        {
            "typeID": 34,
            "groupID": 1,
            "name": {"en": "Tritanium"},
            "description": {"en": 'A "quoted", description\nwith café'},
            "metaGroupID": 99 if missing_optional == "meta" else 2,
            "marketGroupID": 1,
            "published": True,
        },
        {
            "typeID": 35,
            "groupID": 1,
            "name": {"en": "Hidden"},
            "published": False,
            **({"marketGroupID": 99} if missing_optional == "market" else {}),
        },
    ]
    (directory / "data" / "types.jsonl").write_text(
        "".join(json.dumps(record) + "\n" for record in type_records)
    )
    manifest_path.write_text(json.dumps(manifest))
    return directory


def test_types_export_uses_validated_records_and_release(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Export linked names, published types, and optional unpublished types."""
    source = _types_release(tmp_path)
    assert _invoke(settings, "create", "--from", str(source)).exit_code == 0
    destination = tmp_path / "output"
    database = settings.eve_link_settings.eve_sd_settings.sde_database_file
    before = database.read_bytes()
    args = ["export", "types", "--legacy-static", "--to", str(destination)]

    result = CliRunner().invoke(app, args, obj={SETTINGS_KEY: settings})
    assert result.exit_code == 0, result.output
    path = destination / f"types-release-{source.name}.csv"
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [row["typeID"] for row in rows] == ["34"]
    assert rows[0]["group_name"] == "Frigates"
    assert rows[0]["categoryID"] == "6"
    assert rows[0]["category_name"] == "Ships"
    assert rows[0]["market_group_path"] == "Ships"
    assert rows[0]["meta_group_name"] == "Tech II"
    assert rows[0]["description"] == 'A "quoted", description\nwith café'
    assert database.read_bytes() == before

    result = CliRunner().invoke(
        app,
        [*args, "--include-unpublished", "--overwrite"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 0, result.output
    with path.open(encoding="utf-8", newline="") as stream:
        assert [row["typeID"] for row in csv.DictReader(stream)] == ["34", "35"]


def test_types_export_reports_missing_group(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Reject a dangling required group reference before writing output."""
    source = _types_release(tmp_path, missing_group=True)
    assert _invoke(settings, "create", "--from", str(source)).exit_code == 0
    destination = tmp_path / "output"

    result = CliRunner().invoke(
        app,
        ["export", "types", "--legacy-static", "--to", str(destination)],
        obj={SETTINGS_KEY: settings},
    )

    assert result.exit_code != 0
    assert "group" in result.stderr
    assert not destination.exists()


def test_types_export_reports_missing_category(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Reject a dangling category reference and identify the source release."""
    source = _types_release(tmp_path, missing_category=True)
    assert _invoke(settings, "create", "--from", str(source)).exit_code == 0
    destination = tmp_path / "output"

    result = CliRunner().invoke(
        app,
        ["export", "types", "--legacy-static", "--to", str(destination)],
        obj={SETTINGS_KEY: settings},
    )

    assert result.exit_code != 0
    assert "category" in result.stderr
    assert source.name in result.stderr
    assert not destination.exists()


@pytest.mark.parametrize("missing", ["meta", "market"])
def test_types_export_reports_invalid_optional_references(
    settings: EveArgusSettings, tmp_path: Path, missing: str
) -> None:
    """Distinguish absent optional references from references to missing groups."""
    source = _types_release(tmp_path, missing_optional=missing)
    assert _invoke(settings, "create", "--from", str(source)).exit_code == 0
    destination = tmp_path / "output"

    result = CliRunner().invoke(
        app,
        [
            "export",
            "types",
            "--legacy-static",
            "--to",
            str(destination),
            "--include-unpublished",
        ],
        obj={SETTINGS_KEY: settings},
    )

    assert result.exit_code != 0
    assert missing in result.stderr
    assert source.name in result.stderr
    assert not destination.exists()
