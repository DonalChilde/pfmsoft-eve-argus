"""Synthetic native static generations for report integration tests."""

from collections.abc import Callable
from pathlib import Path
from unittest.mock import Mock

import pytest

from pfmsoft.eve_argus.settings import get_settings
from pfmsoft.eve_argus.static import ReleaseSource, import_release
from pfmsoft.eve_argus.static.metadata import SUPPORTED_DATASETS, supported_schemas

RELEASE = "20260101T000000Z"
Dataset = tuple[str, list[dict[str, object]]]


@pytest.fixture
def make_report_sde(tmp_path: Path) -> Callable[[Path, dict[str, Dataset]], Path]:
    """Create a native generation beside the test's dynamic database."""

    def create(dynamic_path: Path, datasets: dict[str, Dataset]) -> Path:
        records = {
            name: datasets[name][1] if name in datasets else []
            for name in SUPPORTED_DATASETS
        }
        if not records["groups"]:
            group_ids = {
                identifier
                for record in records["types"]
                if isinstance(identifier := record["groupID"], int)
            }
            records["groups"] = [
                {
                    "groupID": group_id,
                    "categoryID": 1,
                    "name": {"en": "Group"},
                    "published": True,
                }
                for group_id in sorted(group_ids)
            ]
        if not records["categories"]:
            category_ids = {
                identifier
                for record in records["groups"]
                if isinstance(identifier := record["categoryID"], int)
            }
            records["categories"] = [
                {
                    "categoryID": category_id,
                    "name": {"en": "Category"},
                    "published": True,
                }
                for category_id in sorted(category_ids)
            ]
        source = Mock(spec=ReleaseSource)
        source.release_id = RELEASE
        source.build_number = 1
        source.tenant = "tranquility"
        source.schema.side_effect = supported_schemas().__getitem__
        source.records.side_effect = records.__getitem__
        settings = get_settings(dynamic_path.parent)
        generation = import_release(settings, source=source)
        return (
            settings.application_directory
            / "static"
            / "releases"
            / (generation.generation_id + ".sqlite")
        )

    return create
