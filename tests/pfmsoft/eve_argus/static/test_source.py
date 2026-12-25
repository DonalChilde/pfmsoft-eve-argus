"""Tests for the pinned official-source boundary."""

from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, call, patch

import pytest
from pfmsoft.eve_sd import SdeClient, SdeDatabase
from pfmsoft.eve_sd.errors import DatasetNotFoundError

from pfmsoft.eve_argus.static.source import (
    open_release_source,
    temporary_release_source,
)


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


@pytest.mark.parametrize(
    ("attribute", "replacement"),
    [
        ("release_id", "another-release"),
        ("build_number", 999),
        ("tenant", "another-tenant"),
    ],
)
def test_source_identity_cannot_change_during_reads(
    tmp_path: Path, attribute: str, replacement: str | int
) -> None:
    """Keep release reads and their reported identity pinned to one manifest."""
    database = MagicMock(spec=SdeDatabase)
    database.__enter__.return_value = database
    database.tenant = "tranquility"
    database.get_release.return_value = SimpleNamespace(
        release_id="release", build_number=123
    )
    database.get_paged_records.return_value = [(34, {"typeID": 34})]
    with patch(
        "pfmsoft.eve_argus.static.source.SdeDatabase.open", return_value=database
    ):
        with open_release_source(tmp_path / "source.sqlite") as source:
            with pytest.raises(AttributeError):
                setattr(source, attribute, replacement)
            assert list(source.records("types")) == [{"typeID": 34}]
            assert (source.release_id, source.build_number, source.tenant) == (
                "release",
                123,
                "tranquility",
            )
    database.get_paged_records.assert_called_once_with(
        "types", release="release", limit=500, offset=0
    )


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


@pytest.mark.parametrize("read_kind", ["schema", "records"])
def test_source_normalizes_missing_dataset_errors(
    tmp_path: Path, read_kind: str
) -> None:
    """Translate Eve-SD missing-dataset errors to the neutral source contract."""
    from pfmsoft.eve_argus.static import SourceDatasetNotFoundError

    database = MagicMock(spec=SdeDatabase)
    database.__enter__.return_value = database
    database.tenant = "tranquility"
    database.get_release.return_value = SimpleNamespace(
        release_id="release", build_number=123
    )
    database.get_schema.side_effect = DatasetNotFoundError("schema is missing")
    database.get_paged_records.side_effect = DatasetNotFoundError("records missing")
    with patch(
        "pfmsoft.eve_argus.static.source.SdeDatabase.open", return_value=database
    ):
        with open_release_source(tmp_path / "source.sqlite") as source:
            with pytest.raises(SourceDatasetNotFoundError, match="types"):
                if read_kind == "schema":
                    source.schema("types")
                else:
                    list(source.records("types"))


def test_temporary_source_closes_and_removes_storage_after_caller_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep the caller's client open and clean the temporary database on failure."""
    client = Mock(spec=SdeClient)
    database = MagicMock(spec=SdeDatabase)
    database.__enter__.return_value = database
    database.tenant = "tranquility"
    database.get_release.return_value = SimpleNamespace(
        release_id="release", build_number=123
    )
    paths: list[Path] = []

    def create(path: Path, **_kwargs: object) -> nullcontext[None]:
        paths.append(path)
        path.touch()
        return nullcontext()

    create_source = Mock(side_effect=create)
    monkeypatch.setattr(
        "pfmsoft.eve_argus.static.source.SdeDatabase.create", create_source
    )
    monkeypatch.setattr(
        "pfmsoft.eve_argus.static.source.SdeDatabase.open",
        Mock(return_value=database),
    )
    monkeypatch.setattr(
        "pfmsoft.eve_argus.static.source.TemporaryDirectory",
        lambda *, prefix: TemporaryDirectory(prefix=prefix, dir=tmp_path),
    )
    progress = Mock()
    with pytest.raises(ValueError, match="caller failed"):
        with temporary_release_source(
            tenant="tranquility", source=client, progress=progress
        ) as source:
            assert source.release_id == "release"
            assert paths[0].is_file()
            raise ValueError("caller failed")
    assert not paths[0].parent.exists()
    create_source.assert_called_once()
    args, kwargs = create_source.call_args
    assert args == (paths[0],)
    assert kwargs["tenant"] == "tranquility"
    assert kwargs["source"] is client
    legacy_progress = kwargs["progress"]
    assert callable(legacy_progress)
    from pfmsoft.eve_sd.models import DownloadProgress

    legacy_progress(
        DownloadProgress(dataset="types", asset_type="schema", completed=1, total=2)
    )
    from pfmsoft.eve_argus.static import SourceProgress

    progress.assert_called_once_with(
        SourceProgress(dataset="types", asset_type="schema", completed=1, total=2)
    )
    database.__exit__.assert_called_once()
    client.close.assert_not_called()
    with pytest.raises(RuntimeError, match="closed"):
        source.schema("types")
