"""Side-effect-free paths for the Argus-owned static store."""

from dataclasses import dataclass
from pathlib import Path

from pfmsoft.eve_argus.settings import EveArgusSettings


def validate_tenant(settings: EveArgusSettings, *, tenant: str) -> None:
    """Require static data to belong to the application's configured SDE tenant."""
    expected = settings.eve_link_settings.eve_sd_settings.default_tenant
    if tenant != expected:
        raise ValueError(
            f"Static tenant {tenant!r} does not match configured tenant {expected!r}."
        )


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
