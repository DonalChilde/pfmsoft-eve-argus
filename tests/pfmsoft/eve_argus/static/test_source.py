"""Tests for the pinned official-source boundary."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

import pytest
from pfmsoft.eve_sd import SdeDatabase

from pfmsoft.eve_argus.static.source import open_release_source


def test_source_pins_identity_and_pages_raw_records(tmp_path: Path) -> None:
    """Pin every read to one manifest and never request generated source models."""
    database = MagicMock(spec=SdeDatabase)
    database.__enter__.return_value = database
    database.tenant = "tranquility"
    database.get_release.return_value = SimpleNamespace(
        release_id="release", build_number=123
    )
    database.get_schema.return_value = {"type": "object"}
    first = [(identifier, {"typeID": identifier}) for identifier in range(500)]
    database.get_paged_records.side_effect = [first, [(500, {"typeID": 500})]]
    path = tmp_path / "source.sqlite"
    with patch(
        "pfmsoft.eve_argus.static.source.SdeDatabase.open", return_value=database
    ) as opened:
        with open_release_source(path) as source:
            assert source.release_id == "release"
            assert source.build_number == 123
            assert source.tenant == "tranquility"
            assert source.schema("types") == {"type": "object"}
            assert list(source.records("types")) == [
                {"typeID": identifier} for identifier in range(501)
            ]
    opened.assert_called_once_with(path)
    database.get_release.assert_called_once_with(None)
    database.get_schema.assert_called_once_with("types", release="release")
    assert database.get_paged_records.call_args_list == [
        call("types", release="release", limit=500, offset=0),
        call("types", release="release", limit=500, offset=500),
    ]
    database.__exit__.assert_called_once()
    with pytest.raises(RuntimeError, match="closed"):
        source.schema("types")
    with pytest.raises(RuntimeError, match="closed"):
        list(source.records("types"))


def test_selected_release_and_source_failure(tmp_path: Path) -> None:
    """Select a retained manifest explicitly and propagate source read failures."""
    database = MagicMock(spec=SdeDatabase)
    database.__enter__.return_value = database
    database.tenant = "tranquility"
    database.get_release.return_value = SimpleNamespace(
        release_id="older", build_number=1
    )
    database.get_schema.side_effect = ValueError("Source schema is corrupt")
    with patch(
        "pfmsoft.eve_argus.static.source.SdeDatabase.open", return_value=database
    ):
        with pytest.raises(ValueError, match="corrupt"):
            with open_release_source(
                tmp_path / "source.sqlite", release="older"
            ) as source:
                source.schema("types")
    database.get_release.assert_called_once_with("older")
    database.get_schema.assert_called_once_with("types", release="older")
    database.__exit__.assert_called_once()
