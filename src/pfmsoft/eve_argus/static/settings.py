"""Side-effect-free paths for the Argus-owned static store."""

from dataclasses import dataclass
from pathlib import Path

from pfmsoft.eve_argus.settings import EveArgusSettings


@dataclass(frozen=True, slots=True, kw_only=True)
class StaticSettings:
    """One application-owned static database root."""

    root: Path

    @property
    def catalog(self) -> Path:
        """Return the release and import-report metadata database path."""
        return self.root / "catalog.sqlite"

    @property
    def releases(self) -> Path:
        """Return the completed generation directory."""
        return self.root / "releases"

    @property
    def staging(self) -> Path:
        """Return the offline import staging directory."""
        return self.root / "staging"

    @classmethod
    def from_application(cls, settings: EveArgusSettings) -> StaticSettings:
        """Resolve paths without initializing resources."""
        return cls(root=settings.application_directory / "static")
