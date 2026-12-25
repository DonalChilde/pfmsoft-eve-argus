"""Source-neutral contract for reading a pinned static release."""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True, slots=True, kw_only=True)
class SourceProgress:
    """Progress for one asset handled by a static release source."""

    dataset: str
    asset_type: Literal["jsonl", "schema"]
    completed: int
    total: int


type SourceProgressCallback = Callable[[SourceProgress], None]


class SourceDatasetNotFoundError(LookupError):
    """The source does not contain a requested dataset or schema."""


class ReleaseSource(Protocol):
    """Pinned official source boundary, owned by the caller."""

    @property
    def release_id(self) -> str:
        """Pinned official release identity."""
        ...

    @property
    def build_number(self) -> int:
        """Pinned official build number."""
        ...

    @property
    def tenant(self) -> str:
        """Official source tenant."""
        ...

    def schema(self, dataset: str) -> dict[str, object]:
        """Read a schema; raise SourceDatasetNotFoundError when it is absent."""
        ...

    def records(self, dataset: str) -> Iterable[Mapping[str, object]]:
        """Read raw records; raise SourceDatasetNotFoundError when absent."""
        ...
