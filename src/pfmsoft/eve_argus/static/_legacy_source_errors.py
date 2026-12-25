"""Compatibility for source adapters that still raise Eve-SD errors."""

from pfmsoft.eve_sd.errors import DatasetNotFoundError
from pfmsoft.eve_sd.errors import SdeError as LegacySourceError

from pfmsoft.eve_argus.static.release_source import SourceDatasetNotFoundError

__all__ = ["LegacySourceError", "MISSING_DATASET_ERRORS"]

MISSING_DATASET_ERRORS = (SourceDatasetNotFoundError, DatasetNotFoundError)
