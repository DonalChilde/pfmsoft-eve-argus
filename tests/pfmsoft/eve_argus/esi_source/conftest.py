"""Test helpers for the ESI source package."""

from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime
from typing import Any

import msgspec
import pytest
from pfmsoft.eve_link import EsiError, EsiFailure, EsiRequest, EsiResult, EsiSuccess


def request_record(request: EsiRequest) -> dict[str, Any]:
    """Build the sanitized request mapping stored in an ESI result."""
    record: dict[str, Any] = {"operation_id": request.operation_id}
    for field in (
        "compatibility_date",
        "authorization",
        "path_parameters",
        "query_parameters",
        "header_parameters",
        "request_body",
    ):
        value = getattr(request, field)
        if value is not msgspec.UNSET:
            record[field] = msgspec.to_builtins(value)
    return record


def successful_result(
    request: EsiRequest,
    data: object,
    *,
    input_index: int = 0,
    received_at: datetime | None = datetime(2026, 11, 19, 12, tzinfo=UTC),
    expires_at: datetime | None = datetime(2026, 11, 19, 13, tzinfo=UTC),
) -> EsiResult:
    """Create a successful result correlated with one request."""
    return EsiResult(
        input_index=input_index,
        request=request_record(request),
        result=EsiSuccess(
            data=data,
            http_status=200,
            received_at=received_at,
            expires_at=expires_at,
            cache_status="miss",
        ),
    )


def failed_result(request: EsiRequest, *, input_index: int = 0) -> EsiResult:
    """Create a failed result correlated with one request."""
    return EsiResult(
        input_index=input_index,
        request=request_record(request),
        result=EsiFailure(
            error=EsiError(code="http_error", message="ESI request failed")
        ),
    )


class StubJob:
    """Minimal EveLink job that yields correlated results lazily."""

    def __init__(
        self,
        requests: EsiRequest | Iterator[EsiRequest],
        result_factory: Callable[[EsiRequest, int], EsiResult],
        *,
        terminal_error: Exception | None = None,
    ) -> None:
        """Initialize lazy result generation for the supplied requests."""
        self.requests = requests
        self.result_factory = result_factory
        self.terminal_error = terminal_error
        self.submitted: list[EsiRequest] = []
        self.closed = False

    async def __aenter__(self) -> StubJob:
        """Return this job as the active async context."""
        return self

    async def __aexit__(self, *args: object) -> None:
        """Record that the source closed the job context."""
        self.closed = True

    async def results(self) -> AsyncIterator[EsiResult]:
        """Yield each generated result in publication order."""
        requests: Iterator[EsiRequest] = (
            iter((self.requests,))
            if isinstance(self.requests, EsiRequest)
            else self.requests
        )
        for index, request in enumerate(requests):
            self.submitted.append(request)
            yield self.result_factory(request, index)
        if self.terminal_error is not None:
            raise self.terminal_error


class StubEveLink:
    """Record job input and provide a lazy result factory."""

    def __init__(
        self,
        result_factory: Callable[[EsiRequest, int], EsiResult],
        *,
        terminal_error: Exception | None = None,
    ) -> None:
        """Store the deterministic result factory used by tests."""
        self.result_factory = result_factory
        self.terminal_error = terminal_error
        self.job: StubJob | None = None

    def run(
        self, requests: EsiRequest | Iterator[EsiRequest], *, details: bool = False
    ) -> StubJob:
        """Create and retain a lazy stub job."""
        self.job = StubJob(
            requests,
            self.result_factory,
            terminal_error=self.terminal_error,
        )
        return self.job


@pytest.fixture
def fixed_received_at() -> datetime:
    """Return a fixed UTC timestamp for response tests."""
    return datetime(2026, 11, 19, 12, tzinfo=UTC)
