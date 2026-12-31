"""Market-history CLI selection against synthetic release-based static data."""

import json
import sqlite3
from collections.abc import Callable
from contextlib import closing, nullcontext
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, Mock

import pytest
from typer.testing import CliRunner, Result

from pfmsoft.eve_argus.application import market_history_selection as selection
from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.cli.fetch import market_history as command
from pfmsoft.eve_argus.dynamic import util
from pfmsoft.eve_argus.market_history_new import HistoryKey, UpdateResult
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings, get_settings
from pfmsoft.eve_argus.static import (
    Blueprint_Activity,
    Blueprint_Material,
    Blueprint_Product,
    BlueprintRecord,
    Position3D,
    RegionRecord,
    TypeMaterials_Material,
    TypeMaterialsRecord,
    TypeRecord,
)

RELEASE = "20260101T000000Z"


@dataclass(slots=True, kw_only=True)
class Environment:
    """Local synthetic SDE and mocked ESI fetch dependencies."""

    settings: EveArgusSettings
    dynamic_path: Path
    static_path: Path
    fetch: AsyncMock
    discovery: AsyncMock
    manager: Mock
    source: Mock


@pytest.fixture
def environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_report_sde: Callable[
        [Path, dict[str, tuple[str, list[dict[str, object]]]]], Path
    ],
) -> Environment:
    """Create real release and dynamic databases; prevent real network calls."""
    dynamic_path = tmp_path / "dynamic.sqlite"
    with closing(sqlite3.connect(dynamic_path)) as connection:
        connection.executescript(util.load_table_definitions())
    static_path = make_report_sde(
        dynamic_path,
        {
            "mapRegions": (
                "regionID",
                [
                    {
                        "regionID": 100,
                        "name": {"en": "Example"},
                        "constellationIDs": [],
                        "nebulaID": 1,
                        "position": {"x": 0, "y": 0, "z": 0},
                    }
                ],
            ),
            "marketGroups": (
                "marketGroupID",
                [
                    {"marketGroupID": 1, "name": {"en": "Root"}, "hasTypes": False},
                    {
                        "marketGroupID": 2,
                        "parentGroupID": 1,
                        "name": {"en": "First"},
                        "hasTypes": True,
                    },
                    {
                        "marketGroupID": 3,
                        "parentGroupID": 1,
                        "name": {"en": "Second"},
                        "hasTypes": True,
                    },
                ],
            ),
            "types": (
                "typeID",
                [
                    {
                        "typeID": 10,
                        "groupID": 1,
                        "name": {"en": "Ten"},
                        "published": True,
                        "marketGroupID": 2,
                    },
                    {
                        "typeID": 11,
                        "groupID": 1,
                        "name": {"en": "Eleven"},
                        "published": False,
                        "marketGroupID": 2,
                    },
                    {
                        "typeID": 12,
                        "groupID": 1,
                        "name": {"en": "Twelve"},
                        "published": True,
                        "marketGroupID": 3,
                    },
                    {
                        "typeID": 13,
                        "groupID": 1,
                        "name": {"en": "Thirteen"},
                        "published": True,
                    },
                    {
                        "typeID": 14,
                        "groupID": 1,
                        "name": {"en": "Fourteen"},
                        "published": False,
                        "marketGroupID": 3,
                    },
                ],
            ),
            "blueprints": (
                "blueprintTypeID",
                [
                    {
                        "blueprintTypeID": 10,
                        "maxProductionLimit": 1,
                        "activities": {
                            "manufacturing": {
                                "time": 60,
                                "materials": [
                                    {"typeID": value, "quantity": 1}
                                    for value in (11, 12, 13, 99)
                                ],
                                "products": [{"typeID": 10, "quantity": 1}],
                                "skills": [{"typeID": 14, "level": 1}],
                            }
                        },
                    }
                ],
            ),
            "typeMaterials": (
                "typeID",
                [
                    {
                        "typeID": 10,
                        "materials": [
                            {"materialTypeID": value, "quantity": 1}
                            for value in (11, 12, 13)
                        ],
                    }
                ],
            ),
        },
    )
    settings = Mock(spec=EveArgusSettings, language="en")
    settings.application_directory = tmp_path
    settings.argus_dynamic_database = dynamic_path
    settings.eve_link_settings = get_settings(tmp_path).eve_link_settings
    settings.compatibility_date = None
    settings.market_history_new_database = tmp_path / "market-history-new.sqlite"
    settings.market_history_database = tmp_path / "market-history-legacy.sqlite"

    snapshot = Mock()
    snapshot.release_id = "argus-release"
    snapshot.regions.return_value = {
        100: RegionRecord(
            region_id=100,
            name="Beispiel",
            constellation_ids=(),
            nebula_id=1,
            position=Position3D(x=0, y=0, z=0),
        )
    }
    snapshot.types.return_value = {
        10: TypeRecord(
            type_id=10, group_id=1, name="Ten", published=True, market_group_id=2
        ),
        11: TypeRecord(
            type_id=11, group_id=1, name="Eleven", published=False, market_group_id=2
        ),
        12: TypeRecord(
            type_id=12, group_id=1, name="Twelve", published=True, market_group_id=3
        ),
        13: TypeRecord(type_id=13, group_id=1, name="Thirteen", published=True),
        14: TypeRecord(
            type_id=14, group_id=1, name="Fourteen", published=False, market_group_id=3
        ),
    }
    snapshot.market_type_ids.return_value = {10, 11, 12, 14}
    snapshot.market_group_paths.return_value = {
        1: ((1,), ("Root",)),
        2: ((1, 2), ("Root", "First")),
        3: ((1, 3), ("Root", "Second")),
    }
    snapshot.blueprints.return_value = {
        10: BlueprintRecord(
            blueprint_type_id=10,
            max_production_limit=1,
            activities={
                "manufacturing": Blueprint_Activity(
                    time=60,
                    materials=(Blueprint_Material(type_id=11, quantity=1),),
                    products=(Blueprint_Product(type_id=12, quantity=1),),
                    skills=(),
                )
            },
        )
    }
    snapshot.type_materials.return_value = {
        10: TypeMaterialsRecord(
            type_id=10,
            materials=(
                TypeMaterials_Material(material_type_id=11, quantity=1),
                TypeMaterials_Material(material_type_id=12, quantity=1),
            ),
            randomized_materials=(),
        )
    }
    monkeypatch.setattr(
        command, "open_static_snapshot", Mock(return_value=nullcontext(snapshot))
    )

    link = Mock()
    link.__aenter__ = AsyncMock(return_value=link)
    link.__aexit__ = AsyncMock(return_value=False)
    monkeypatch.setattr(command, "create_eve_link", AsyncMock(return_value=link))
    source = Mock()
    source.market_types = AsyncMock(
        return_value=SimpleNamespace(type_ids={10, 11, 12, 13, 14, 99})
    )
    monkeypatch.setattr(command, "EsiSource", Mock(return_value=source))

    service = Mock()

    async def fetch_region(
        *,
        region_id: int,
        type_ids: set[int],
        on_result: Callable[[UpdateResult], None],
        on_progress: object = None,
    ) -> None:
        for type_id in sorted(type_ids):
            on_result(
                UpdateResult(
                    key=HistoryKey(region_id=region_id, type_id=type_id),
                    outcome="fresh",
                )
            )

    fetch = AsyncMock(side_effect=fetch_region)
    service.update_region = fetch
    monkeypatch.setattr(command, "HistoryService", Mock(return_value=service))

    manager = Mock()
    manager.__aenter__ = AsyncMock()
    manager.__aexit__ = AsyncMock(return_value=False)
    discovery = source.market_types
    return Environment(
        settings=settings,
        dynamic_path=dynamic_path,
        static_path=static_path,
        fetch=fetch,
        discovery=discovery,
        manager=manager,
        source=source,
    )


def invoke(environment: Environment, *args: str) -> Result:
    """Invoke the root command with isolated settings."""
    return CliRunner().invoke(
        app,
        [
            "fetch",
            "market-history",
            "--region-id",
            "100",
            *args,
        ],
        obj={SETTINGS_KEY: environment.settings},
    )


def test_static_history_candidates_use_materials_and_products_not_skills() -> None:
    """Include blueprint activities and fixed materials, not unrelated inputs."""
    from pfmsoft.eve_argus.static import (
        Blueprint_Activity,
        Blueprint_Material,
        Blueprint_Product,
        Blueprint_Skill,
        BlueprintRecord,
        TypeMaterials_Material,
        TypeMaterials_RandomizedMaterial,
        TypeMaterialsRecord,
    )

    blueprint = BlueprintRecord(
        blueprint_type_id=10,
        max_production_limit=1,
        activities={
            "manufacturing": Blueprint_Activity(
                time=1,
                materials=(Blueprint_Material(type_id=11, quantity=1),),
                products=(Blueprint_Product(type_id=12, quantity=1),),
                skills=(Blueprint_Skill(type_id=13, level=1),),
            ),
            "copying": Blueprint_Activity(
                time=1,
                materials=(Blueprint_Material(type_id=14, quantity=1),),
                products=None,
                skills=None,
            ),
            "research_time": Blueprint_Activity(
                time=1, materials=None, products=None, skills=None
            ),
        },
    )
    material = TypeMaterialsRecord(
        type_id=20,
        materials=(TypeMaterials_Material(material_type_id=21, quantity=1),),
        randomized_materials=(
            TypeMaterials_RandomizedMaterial(
                material_type_id=22, quantity_min=0, quantity_max=1
            ),
        ),
    )
    assert selection._industry_type_ids({10: blueprint}) == {10, 11, 12, 14}
    assert selection._material_type_ids({20: material}) == {20, 21}


@pytest.mark.parametrize(
    ("mode", "ids", "expected"),
    [
        ("explicit", frozenset({11, 99}), {11, 99}),
        ("validated", frozenset({10, 12}), {10, 12}),
        ("market", frozenset[int](), {10, 12}),
        ("industry", frozenset[int](), {10, 12}),
        ("scrapmetal", frozenset[int](), {10, 12}),
    ],
)
def test_python_selection_uses_one_release_without_cli(
    environment: Environment, mode: str, ids: frozenset[int], expected: set[int]
) -> None:
    """Applications can select explicit, validated, and static-derived type IDs."""
    import asyncio

    from pfmsoft.eve_argus.application.market_history_selection import (
        HistorySelectionRequest,
        SelectionMode,
        prepare_history_selection,
        resolve_history_region,
    )

    selection = prepare_history_selection(
        environment.settings,
        request=HistorySelectionRequest(
            region_ids=(100,), mode=SelectionMode(mode), type_ids=ids
        ),
    )
    result = asyncio.run(resolve_history_region(selection, region_id=100))

    assert selection.release_id == RELEASE
    from pfmsoft.eve_argus.static import RegionRecord

    assert isinstance(selection.regions[100], RegionRecord)
    assert selection.regions[100].name == "Example"
    assert result.type_ids == expected
    environment.discovery.assert_not_awaited()
    environment.fetch.assert_not_awaited()


@pytest.mark.parametrize(
    "paths",
    [
        {1: ((), ())},
        {1: ((1,), ())},
        {1: ((2, 1), ("Missing", "Root"))},
        {1: ((2,), ("Wrong leaf",))},
    ],
)
def test_native_selection_rejects_invalid_paths(
    paths: dict[int, tuple[tuple[int, ...], tuple[str, ...]]],
) -> None:
    """Do not select types from missing or inconsistent native paths."""
    from pfmsoft.eve_argus.static.models import TypeRecord

    record = TypeRecord(type_id=10, group_id=1, name="Ten", published=True)
    with pytest.raises(ValueError, match="Invalid market path for group 1"):
        selection.select_market_type_ids(
            market_groups=paths,
            types={10: record},
            include=set(),
            exclude=set(),
        )


def test_argus_history_missing_catalog_never_falls_back(
    environment: Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Default CLI and Python selection never fall back to a legacy database."""
    legacy = Mock(side_effect=AssertionError("legacy used"))
    monkeypatch.setattr("pfmsoft.eve_sd.SdeDatabase.open", legacy)
    monkeypatch.setattr(
        command,
        "open_static_snapshot",
        Mock(side_effect=FileNotFoundError("Static catalog does not exist")),
    )
    monkeypatch.setattr(
        selection,
        "open_static_snapshot",
        Mock(side_effect=FileNotFoundError("Static catalog does not exist")),
    )
    request = selection.HistorySelectionRequest(
        region_ids=(100,), mode=selection.SelectionMode.INDUSTRY
    )
    with pytest.raises(FileNotFoundError, match="Static catalog does not exist"):
        selection.prepare_history_selection(environment.settings, request=request)
    result = CliRunner().invoke(
        app,
        [
            "fetch",
            "market-history",
            "--region-id",
            "100",
            "--industry-types",
            "--quiet",
        ],
        obj={SETTINGS_KEY: environment.settings},
    )
    assert result.exit_code == 1
    assert "Static catalog does not exist" in result.stderr
    legacy.assert_not_called()
    environment.manager.__aenter__.assert_not_awaited()
    environment.fetch.assert_not_awaited()


def test_python_active_selection_releases_static_lock_before_discovery(
    environment: Environment,
) -> None:
    """Active discovery filters against the prepared release without holding its lock."""
    import asyncio

    from pfmsoft.eve_argus.application.market_history_selection import (
        HistorySelectionRequest,
        SelectionMode,
        prepare_history_selection,
        resolve_history_region,
    )

    assert isinstance(environment.settings, Mock)
    environment.settings.language = "de"
    selection = prepare_history_selection(
        environment.settings,
        request=HistorySelectionRequest(
            region_ids=(100,),
            mode=SelectionMode.ACTIVE,
            include=frozenset({2}),
        ),
    )

    environment.settings.language = "en"
    discovered = {10, 11, 12, 13, 99}

    async def discover(*_args: object, **_kwargs: object) -> SimpleNamespace:
        with closing(sqlite3.connect(environment.dynamic_path, timeout=0)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.rollback()
        return SimpleNamespace(type_ids=discovered)

    environment.discovery.side_effect = discover
    result = asyncio.run(
        resolve_history_region(selection, region_id=100, esi=environment.source)
    )

    assert result.type_ids == {10}
    assert result.unknown_ids == (99,)
    assert result.unpublished_count == 1
    assert result.nonmarket_count == 2
    assert discovered == {10, 11, 12, 13, 99}
    environment.discovery.assert_awaited_once()
    assert environment.discovery.await_args is not None
    assert environment.discovery.await_args.kwargs["language"] == "de"


def test_python_selection_rejects_bad_requests_before_static_access(
    environment: Environment,
) -> None:
    """Invalid direct requests cannot silently select an unintended dataset."""
    from pfmsoft.eve_argus.application.market_history_selection import (
        HistorySelectionRequest,
        SelectionMode,
        prepare_history_selection,
    )

    for request in (
        HistorySelectionRequest(region_ids=(), mode=SelectionMode.MARKET),
        HistorySelectionRequest(region_ids=(100,), mode=cast(SelectionMode, "invalid")),
        HistorySelectionRequest(region_ids=(100,), mode=SelectionMode.EXPLICIT),
        HistorySelectionRequest(
            region_ids=(100,), mode=SelectionMode.ACTIVE, type_ids=frozenset({10})
        ),
        HistorySelectionRequest(
            region_ids=(100,),
            mode=SelectionMode.EXPLICIT,
            type_ids=frozenset({10}),
            include=frozenset({2}),
        ),
    ):
        with pytest.raises(ValueError):
            prepare_history_selection(environment.settings, request=request)
    environment.discovery.assert_not_awaited()
    environment.fetch.assert_not_awaited()


def test_python_active_selection_requires_selected_region_and_client(
    environment: Environment,
) -> None:
    """Invalid active requests fail before making a discovery request."""
    import asyncio

    from pfmsoft.eve_argus.application.market_history_selection import (
        HistorySelectionError,
        HistorySelectionRequest,
        SelectionMode,
        prepare_history_selection,
        resolve_history_region,
    )

    static = prepare_history_selection(
        environment.settings,
        request=HistorySelectionRequest(region_ids=(100,), mode=SelectionMode.ACTIVE),
    )
    with pytest.raises(HistorySelectionError, match="not selected"):
        asyncio.run(
            resolve_history_region(static, region_id=999, esi=environment.source)
        )
    with pytest.raises(HistorySelectionError, match="requires an ESI client"):
        asyncio.run(resolve_history_region(static, region_id=100))
    environment.discovery.assert_not_awaited()


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["--market-types"], {10, 12}),
        (["--active"], {10, 12}),
        (["--industry-types"], {10, 12}),
        (["--scrapmetal"], {10, 12}),
        (["--market-types", "--include", "2"], {10}),
        (["--active", "--exclude", "2"], {12}),
        (["--industry-types", "--exclude", "2"], {12}),
        (["--scrapmetal", "--include", "2"], {10}),
    ],
)
def test_modes_use_validated_current_release(
    environment: Environment, args: list[str], expected: set[int]
) -> None:
    """All selection modes use generated records and release the lock before fetching."""
    result = invoke(environment, *args)
    assert result.exit_code == 0, result.output
    environment.fetch.assert_awaited_once()
    assert environment.fetch.await_args is not None
    assert environment.fetch.await_args.kwargs["type_ids"] == expected


def test_explicit_ids_11_99_are_rejected_by_native_validation(
    environment: Environment,
) -> None:
    """Native explicit IDs reject unpublished and unknown static IDs."""
    result = invoke(environment, "--type-id", "11", "--type-id", "99")
    assert result.exit_code == 2
    assert "unpublished" in result.output
    assert "[11]" in result.output
    assert "unknown" in result.output
    assert "[99]" in result.output
    environment.fetch.assert_not_awaited()


def test_file_validation_of_unpublished_type(
    environment: Environment, tmp_path: Path
) -> None:
    """File selection rejects unpublished types before fetching."""
    selection = tmp_path / "selection.json"
    selection.write_text(json.dumps({"region_ids": [100], "type_ids": [10, 14]}))
    result = invoke(environment, "--from", str(selection), "--quiet")
    assert result.exit_code == 2
    assert "unpublished" in result.output
    assert "[14]" in result.output
    environment.manager.__aenter__.assert_not_awaited()
    environment.fetch.assert_not_awaited()


def test_file_selects_published_market_types(
    environment: Environment, tmp_path: Path
) -> None:
    """Selection files resolve published market types from the current release."""
    selection = tmp_path / "selection.json"
    selection.write_text(json.dumps({"region_ids": [100], "type_ids": [12, 10]}))
    result = invoke(environment, "--from", str(selection), "--quiet")
    assert result.exit_code == 0, result.output
    environment.fetch.assert_awaited_once()
    assert environment.fetch.await_args is not None
    assert environment.fetch.await_args.kwargs["type_ids"] == {10, 12}
