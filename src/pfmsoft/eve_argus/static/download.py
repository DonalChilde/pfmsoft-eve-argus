"""Download the supported datasets from one pinned official SDE manifest."""

import gzip
import http.client
import shutil
import zlib
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from typing import Annotated, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

import msgspec

from pfmsoft.eve_argus.settings import USER_AGENT
from pfmsoft.eve_argus.static.metadata import SUPPORTED_DATASETS
from pfmsoft.eve_argus.static.release_source import (
    ReleaseSource,
    SourceDatasetNotFoundError,
    SourceProgress,
)

type _NonEmpty = Annotated[str, msgspec.Meta(min_length=1)]
type ProgressCallback = Callable[[SourceProgress], None]


class _Jsonl(msgspec.Struct, frozen=True):
    url: _NonEmpty
    schema_url: _NonEmpty = msgspec.field(name="recordSchemaUrl")


class _Table(msgspec.Struct, frozen=True):
    jsonl: _Jsonl


class _Manifest(msgspec.Struct, frozen=True):
    release: _NonEmpty
    build_number: Annotated[int, msgspec.Meta(ge=0)] = msgspec.field(name="buildNumber")
    tables: dict[str, object]


def _validate_url(url: str) -> None:
    try:
        parsed = urlsplit(url)
    except ValueError as error:
        raise ValueError(f"Invalid HTTPS SDE URL: {url!r}") from error
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError(f"Invalid HTTPS SDE URL: {url!r}")


def _download(url: str, destination: Path) -> None:
    _validate_url(url)
    for attempt in range(3):
        try:
            request = Request(url, headers={"User-Agent": USER_AGENT})
            with urlopen(request, timeout=30) as response:
                _validate_url(response.geturl())
                encoding = response.headers.get("Content-Encoding", "").strip().lower()
                with destination.open("wb") as target:
                    if encoding in ("", "identity"):
                        shutil.copyfileobj(response, target, length=64 * 1024)
                    elif encoding == "gzip":
                        with gzip.GzipFile(fileobj=response) as decoded:
                            shutil.copyfileobj(decoded, target, length=64 * 1024)
                    else:
                        raise ValueError(
                            f"Unsupported SDE content encoding: {encoding}"
                        )
                # HTTPResponse.read(size) can silently stop before Content-Length.
                if response.length:
                    raise http.client.IncompleteRead(b"", response.length)
            return
        except EOFError as error:
            if attempt == 2:
                raise ValueError(
                    f"Invalid compressed SDE asset {url}: {error}"
                ) from error
            sleep(0.25 * 2**attempt)
        except (gzip.BadGzipFile, zlib.error) as error:
            raise ValueError(f"Invalid compressed SDE asset {url}: {error}") from error
        except http.client.InvalidURL as error:
            raise ValueError(f"Invalid HTTPS SDE URL: {url!r}") from error
        except (
            HTTPError,
            URLError,
            TimeoutError,
            ConnectionError,
            http.client.HTTPException,
        ) as error:
            retryable = (
                not isinstance(error, HTTPError)
                or error.code
                in {
                    408,
                    429,
                }
                or error.code >= 500
            )
            if not retryable or attempt == 2:
                raise OSError(f"Could not download SDE asset {url}: {error}") from error
            sleep(0.25 * 2**attempt)


@dataclass(slots=True)
class _DownloadState:
    completed: int = 0
    closed: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class _DownloadedSource:
    release_id: str
    build_number: int
    tenant: str
    _tables: dict[str, _Table]
    _directory: Path
    _progress: ProgressCallback | None
    _schemas: dict[str, dict[str, object]] = field(
        default_factory=dict[str, dict[str, object]]
    )
    _downloaded: set[str] = field(default_factory=set[str])
    _state: _DownloadState = field(
        default_factory=_DownloadState, repr=False, compare=False
    )

    def close(self) -> None:
        """Prevent access after the owning context exits."""
        self._state.closed = True

    def _check(self, dataset: str) -> _Table:
        if self._state.closed:
            raise RuntimeError("Downloaded static source is closed")
        if dataset not in SUPPORTED_DATASETS:
            raise SourceDatasetNotFoundError(
                f"Dataset is unavailable from the downloaded source: {dataset}"
            )
        return self._tables[dataset]

    def _fetch(
        self, *, dataset: str, asset: Literal["schema", "jsonl"], url: str, path: Path
    ) -> None:
        _download(url, path)
        self._state.completed += 1
        if self._progress is not None:
            self._progress(
                SourceProgress(
                    dataset=dataset,
                    asset_type=asset,
                    completed=self._state.completed,
                    total=len(SUPPORTED_DATASETS) * 2,
                )
            )

    def schema(self, dataset: str) -> dict[str, object]:
        """Return a copy of the supported schema from the captured manifest."""
        table = self._check(dataset)
        if dataset not in self._schemas:
            path = self._directory / f"{dataset}.schema.json"
            self._fetch(
                dataset=dataset, asset="schema", url=table.jsonl.schema_url, path=path
            )
            try:
                schema = msgspec.json.decode(path.read_bytes(), type=dict[str, object])
            except (msgspec.DecodeError, msgspec.ValidationError) as error:
                raise ValueError(f"Invalid schema for {dataset}: {error}") from error
            self._schemas[dataset] = schema
        return deepcopy(self._schemas[dataset])

    def records(self, dataset: str) -> Generator[Mapping[str, object]]:
        """Download a dataset on first access and stream JSON objects from it."""
        table = self._check(dataset)
        path = self._directory / f"{dataset}.jsonl"
        if dataset not in self._downloaded:
            self._fetch(dataset=dataset, asset="jsonl", url=table.jsonl.url, path=path)
            self._downloaded.add(dataset)
        with path.open("rb") as source:
            for line_number, line in enumerate(source, start=1):
                self._check(dataset)
                try:
                    yield msgspec.json.decode(line, type=dict[str, object])
                except (msgspec.DecodeError, msgspec.ValidationError) as error:
                    raise ValueError(
                        f"Invalid {dataset} record at line {line_number}: {error}"
                    ) from error


@contextmanager
def download_release_source(
    *, tenant: str, progress: ProgressCallback | None = None
) -> Generator[ReleaseSource]:
    """Own a pinned remote release and its temporary downloaded files.

    Schema and dataset files are downloaded on demand. The Argus importer
    reads and validates all supported schemas before requesting any records.
    """
    if not tenant:
        raise ValueError("SDE tenant must not be empty")
    with TemporaryDirectory(prefix="eve-argus-source-") as directory:
        root = Path(directory)
        manifest_path = root / "manifest.json"
        _download(
            f"https://sde.evetech.net/{quote(tenant, safe='')}/latest/",
            manifest_path,
        )
        try:
            manifest = msgspec.json.decode(manifest_path.read_bytes(), type=_Manifest)
        except (msgspec.DecodeError, msgspec.ValidationError) as error:
            raise ValueError(f"Invalid SDE release manifest: {error}") from error
        missing = set(SUPPORTED_DATASETS) - manifest.tables.keys()
        if missing:
            raise ValueError(
                f"SDE release {manifest.release} is missing required datasets: "
                f"{sorted(missing)}. Update Eve Argus or choose a compatible release."
            )
        tables: dict[str, _Table] = {}
        for dataset in SUPPORTED_DATASETS:
            try:
                tables[dataset] = msgspec.convert(manifest.tables[dataset], type=_Table)
            except msgspec.ValidationError as error:
                raise ValueError(
                    f"Invalid SDE manifest entry for {dataset}: {error}"
                ) from error
        source = _DownloadedSource(
            release_id=manifest.release,
            build_number=manifest.build_number,
            tenant=tenant,
            _tables=tables,
            _directory=root,
            _progress=progress,
        )
        try:
            yield source
        finally:
            source.close()
