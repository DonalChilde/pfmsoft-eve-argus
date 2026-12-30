"""Typed errors raised while acquiring and converting ESI results."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pfmsoft.eve_link import EsiResult

if TYPE_CHECKING:
    from pfmsoft.eve_argus.esi_source.models import FetchFailure


class ObserverError(Exception):
    """A synchronous progress or result observer failed."""

    def __init__(self, error: Exception) -> None:
        """Include the original error in the diagnostic."""
        super().__init__(f"Observer failed: {error}")


class EsiSourceError(Exception):
    """Base error for ESI source operations."""


class EsiInputError(EsiSourceError, ValueError):
    """An invalid source input rejected before an ESI request is submitted."""


class EsiCorrelationError(EsiSourceError):
    """An ESI result is missing valid request correlation."""

    def __init__(self, result: EsiResult, message: str) -> None:
        """Preserve the raw result and explain which correlation is invalid."""
        self.result = result
        super().__init__(message)


class EsiRequestError(EsiSourceError):
    """An individual ESI request did not produce a successful response."""

    def __init__(self, result: EsiResult, operation_id: str | None = None) -> None:
        """Preserve the complete failed result."""
        self.result = result
        status = getattr(result.result, "status", type(result.result).__name__)
        operation = f" for {operation_id}" if operation_id is not None else ""
        super().__init__(f"ESI request{operation} failed with outcome {status!r}.")


class EsiResponseValidationError(EsiSourceError):
    """A successful ESI response or its metadata failed typed validation."""

    def __init__(
        self,
        result: EsiResult,
        operation_id: str,
        message: str,
    ) -> None:
        """Preserve the raw result and identify the failed operation."""
        self.result = result
        self.operation_id = operation_id
        super().__init__(f"{operation_id} response validation failed: {message}")


class UniverseNamesAggregateError(EsiSourceError):
    """One or more internal universe-name requests could not be aggregated."""

    def __init__(
        self,
        failures: tuple[FetchFailure, ...],
        *,
        detail: str | None = None,
    ) -> None:
        """Retain every failed internal request outcome."""
        self.failures = failures
        message = detail or f"{len(failures)} internal universe-name request(s) failed."
        super().__init__(message)
