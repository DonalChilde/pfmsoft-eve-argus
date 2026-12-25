"""End-to-end tests for offline Argus static imports and pinned reads."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from pfmsoft.eve_argus.settings import EveArgusSettings, get_settings
from pfmsoft.eve_argus.static.catalog import import_report, rollback_release
from pfmsoft.eve_argus.static.importer import import_release
from pfmsoft.eve_argus.static.metadata import supported_schemas
from pfmsoft.eve_argus.static.read_snapshot import open_static_snapshot


@dataclass
class Source:
    """Controlled source release with no network or Eve-SD dependency."""

    release_id: str = "20261217T111834Z"
    build_number: int = 3857798
    tenant: str = "tranquility"
    schemas: dict[str, dict[str, object]] = field(default_factory=supported_schemas)
    data: dict[str, list[dict[str, object]]] = field(
        default_factory=lambda: {
            "marketGroups": [
                {"marketGroupID": 10, "hasTypes": False, "name": {"en": "Root"}},
                {
                    "marketGroupID": 20,
                    "parentGroupID": 10,
                    "hasTypes": True,
                    "name": {"en": "Ships", "de": "Schiffe"},
                    "description": {"en": "Ship descriptions"},
                },
            ],
            "types": [
                {
                    "typeID": 34,
                    "groupID": 1,
                    "name": {"en": "Mineral", "de": "Mineral DE"},
                    "published": True,
                    "marketGroupID": 20,
                    "volume": 0.01,
                },
                {"typeID": 35, "groupID": 1, "name": {"en": "Hidden"}, "published": False},
                {"typeID": 36, "groupID": 1, "name": {}},
                {"typeID": 37, "groupID": 1, "name": {"en": "Other"}, "published": True},
            ],
        }
    )

    def schema(self, dataset: str) -> dict[str, object]:
        return self.schemas[dataset]

    def records(self, dataset: str) -> Iterable[Mapping[str, object]]:
        return iter(self.data[dataset])


def test_import_localization_publication_and_report(tmp_path: Path) -> None:
    """Persist complete records, fallback diagnostics and release-pinned reads."""
    settings = get_settings(tmp_path)
    result = import_release(settings, source=Source())
    report = import_report(settings, import_id=result.import_id)
    assert report.status == "completed"
    assert report.dataset_counts == {"marketGroups": 2, "types": 4}
    assert len(report.fallbacks) == 48
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.type(34).name == "Mineral"
        assert snapshot.type(34, language="de").name == "Mineral DE"
        assert snapshot.type(36).name == "Undefined"
        assert snapshot.type(34).volume == 0.01
        assert snapshot.type(36).published is None
        assert tuple(snapshot.types(published=True)) == (34, 37)
        assert tuple(snapshot.types(published=False)) == (35,)
        assert len(snapshot.types()) == 4
        assert snapshot.published_type_ids() == (34, 37)
        assert snapshot.market_group(20, language="de").description == "Ship descriptions"
        assert snapshot.market_group(10).description is None
        assert snapshot.resolve_type_market_path(34, language="de") == (
            (10, 20),
            ("Root", "Schiffe"),
        )
        assert snapshot.resolve_type_market_path(37) is None
        with pytest.raises(LookupError, match="999"):
            snapshot.type(999)
        with pytest.raises(ValueError, match="language"):
            snapshot.type(34, language="unknown")  # type: ignore[arg-type]
    with pytest.raises(RuntimeError, match="closed"):
        snapshot.types()


def test_failed_import_preserves_active_and_retains_report(tmp_path: Path) -> None:
    """Report schema failures and never switch away from the verified release."""
    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    broken = Source(release_id="later", build_number=3857799)
    broken.schemas["types"] = {"type": "object"}
    with pytest.raises(ValueError, match="types"):
        import_release(settings, source=broken)
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == first.generation_id
    from pfmsoft.eve_argus.static.catalog import list_import_reports

    reports = list_import_reports(settings)
    assert {r.status for r in reports} == {"completed", "failed"}
    failed = next(r for r in reports if r.status == "failed")
    assert failed.error_message and "types" in failed.error_message


def test_same_release_replacement_and_rollback(tmp_path: Path) -> None:
    """Different generations preserve old files and allow offline rollback."""
    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    source = Source()
    source.data["types"][0]["name"] = {"en": "Changed"}
    second = import_release(settings, source=source)
    assert first.generation_id != second.generation_id
    assert first.database.is_file() and second.database.is_file()
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.type(34).name == "Changed"
    rollback_release(settings, generation_id=first.generation_id)
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.type(34).name == "Mineral"


@pytest.mark.parametrize("broken", ["cycle", "missing-parent", "invalid-type"])
def test_import_rejects_broken_relationships(tmp_path: Path, broken: str) -> None:
    """Never publish unusable derived paths or invalid record values."""
    source = Source()
    if broken == "cycle":
        source.data["marketGroups"][0]["parentGroupID"] = 20
    elif broken == "missing-parent":
        source.data["marketGroups"][0]["parentGroupID"] = 999
    else:
        source.data["types"][0]["published"] = "yes"
    with pytest.raises(ValueError):
        import_release(get_settings(tmp_path), source=source)
    with pytest.raises(LookupError, match="active"):
        with open_static_snapshot(get_settings(tmp_path)):
            pass


def test_capture_language_and_missing_read(tmp_path: Path) -> None:
    """Use captured application language and never initialize while reading."""
    settings = get_settings(tmp_path)
    with pytest.raises(FileNotFoundError):
        with open_static_snapshot(settings):
            pass
    assert not (tmp_path / "static").exists()
    import_release(settings, source=Source())
    (tmp_path / "config.toml").write_text('language = "de"\n', encoding="utf-8")
    german: EveArgusSettings = get_settings(tmp_path)
    with open_static_snapshot(german) as snapshot:
        assert snapshot.type(34).name == "Mineral DE"
        assert snapshot.type(34, language="en").name == "Mineral"
