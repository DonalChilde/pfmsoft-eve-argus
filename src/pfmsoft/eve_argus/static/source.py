"""Owned, release-pinned reads of raw records from an existing Eve-SD database."""

from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory

from pfmsoft.eve_sd import SdeClient, SdeDatabase
from pfmsoft.eve_sd.errors import DatasetNotFoundError
from pfmsoft.eve_sd.models import DownloadProgress

from pfmsoft.eve_argus.static.release_source import (
    SourceDatasetNotFoundError,
    SourceProgress,
)

_PAGE_SIZE = 500
type ProgressCallback = Callable[[SourceProgress], None]


def _legacy_progress_callback(
    progress: ProgressCallback | None,
) -> Callable[[DownloadProgress], None] | None:
    """Adapt Eve-SD download events to the source-neutral progress contract."""
    if progress is None:
        return None

    def report(event: DownloadProgress) -> None:
        progress(
            SourceProgress(
                dataset=event.dataset,
                asset_type=event.asset_type,
                completed=event.completed,
                total=event.total,
            )
        )

    return report


@dataclass(slots=True)
class _SourceState:
    closed: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class SdeReleaseSource:
    """One official release, without generated Eve-SD record models."""

    release_id: str
    build_number: int
    tenant: str
    _database: SdeDatabase
    _state: _SourceState = field(
        default_factory=_SourceState, repr=False, compare=False
    )

    def _check(self) -> None:
        if self._state.closed:
            raise RuntimeError("Static source is closed")

    def schema(self, dataset: str) -> dict[str, object]:
        """Read the retained official schema for the pinned release."""
        self._check()
        try:
            return self._database.get_schema(dataset, release=self.release_id)
        except DatasetNotFoundError as error:
            raise SourceDatasetNotFoundError(
                f"Dataset {dataset!r} is unavailable in the Eve-SD source."
            ) from error

    def records(self, dataset: str) -> Generator[Mapping[str, object]]:
        """Yield unconverted records in bounded pages, including unpublished types."""
        offset = 0
        while True:
            self._check()
            try:
                page = self._database.get_paged_records(
                    dataset, release=self.release_id, limit=_PAGE_SIZE, offset=offset
                )
            except DatasetNotFoundError as error:
                raise SourceDatasetNotFoundError(
                    f"Dataset {dataset!r} is unavailable in the Eve-SD source."
                ) from error
            for _, record in page:
                self._check()
                yield record
            if len(page) < _PAGE_SIZE:
                return
            offset += _PAGE_SIZE


@contextmanager
def open_release_source(
    database: Path, *, release: str | None = None
) -> Generator[SdeReleaseSource]:
    """Own an existing source connection and pin the current or selected release.

    No download, source import or release switch is performed. Eve-SD opens the
    existing file in read/write mode, but this adapter only invokes read APIs.
    Call during offline maintenance; the source must not change while reading.
    """
    with SdeDatabase.open(database) as source_database:
        manifest = source_database.get_release(release)
        source = SdeReleaseSource(
            release_id=manifest.release_id,
            build_number=manifest.build_number,
            tenant=source_database.tenant,
            _database=source_database,
        )
        try:
            yield source
        finally:
            source._state.closed = True


@contextmanager
def temporary_release_source(
    *,
    tenant: str,
    source: Path | SdeClient,
    progress: ProgressCallback | None = None,
) -> Generator[SdeReleaseSource]:
    """Prepare an isolated Eve-SD source and remove it after the context closes.

    The caller owns the source client, if provided. Failures before yielding do
    not start an Argus import or change an existing source database.
    """
    with TemporaryDirectory(prefix="eve-argus-source-") as directory:
        database = Path(directory) / "source.sqlite"
        with SdeDatabase.create(
            database,
            tenant=tenant,
            source=source,
            progress=_legacy_progress_callback(progress),
        ):
            pass
        with open_release_source(database) as selected:
            yield selected
