"""Tests for the ESI source facade."""

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import cast

import pytest
from pfmsoft.eve_link import (
    EsiError,
    EsiFailure,
    EsiRequest,
    EsiResult,
    EveLink,
    EveLinkJobError,
)

from pfmsoft.eve_argus.esi_source import EsiSource, requests
from pfmsoft.eve_argus.esi_source.errors import (
    EsiCorrelationError,
    EsiInputError,
    EsiRequestError,
    EsiResponseValidationError,
    UniverseNamesAggregateError,
)
from pfmsoft.eve_argus.esi_source.models import (
    FetchFailure,
    FetchOutcome,
    FetchSuccess,
    MarketHistoryResponse,
)
from tests.pfmsoft.eve_argus.esi_source.conftest import (
    StubEveLink,
    failed_result,
    successful_result,
)


def test_single_endpoint_returns_typed_response_and_closes_job() -> None:
    """Compose request, execution, and conversion for a single endpoint."""
    link = StubEveLink(
        lambda request, index: successful_result(
            request,
            [],
            input_index=index,
        )
    )
    source = EsiSource(cast(EveLink, link))

    result = asyncio.run(source.market_history(region_id=1, type_id=2))

    assert result.region_id == 1
    assert result.type_id == 2
    assert link.job is not None and link.job.closed


def test_fetch_many_streams_and_closes_on_early_exit() -> None:
    """Close the EveLink job when a caller stops consuming the stream."""
    link = StubEveLink(
        lambda request, index: successful_result(request, [], input_index=index)
    )
    source = EsiSource(cast(EveLink, link))
    stream_requests = (
        requests.market_history(region_id=1, type_id=type_id) for type_id in (2, 3)
    )

    async def consume_one() -> int:
        async with source.fetch_many(stream_requests) as results:
            result = await anext(results)
            return result.input_index

    assert asyncio.run(consume_one()) == 0
    assert link.job is not None and link.job.closed
    assert len(link.job.submitted) == 1


def test_fetch_many_large_input_stays_lazy_for_a_slow_consumer() -> None:
    """Advance a large synchronous input only as its consumer requests results."""
    generated: list[int] = []
    link = StubEveLink(
        lambda request, index: successful_result(request, [], input_index=index)
    )
    source = EsiSource(cast(EveLink, link))

    def request_stream() -> Iterator[EsiRequest]:
        for type_id in range(1, 14_001):
            generated.append(type_id)
            yield requests.market_history(region_id=1, type_id=type_id)

    async def consume_slowly() -> None:
        async with source.fetch_many(request_stream()) as stream:
            for count in range(1, 4):
                await anext(stream)
                await asyncio.sleep(0)
                assert len(generated) == count
                assert link.job is not None
                assert len(link.job.submitted) == count

    asyncio.run(consume_slowly())


def test_fetch_many_empty_input_yields_no_results_and_closes_job() -> None:
    """Support an empty synchronous iterable without fabricating outcomes."""
    link = StubEveLink(lambda request, index: successful_result(request, []))
    source = EsiSource(cast(EveLink, link))

    async def collect() -> list[EsiResult]:
        async with source.fetch_many(iter(())) as stream:
            return [result async for result in stream]

    assert asyncio.run(collect()) == []
    assert link.job is not None and link.job.closed
    assert link.job.submitted == []


def test_fetch_many_rejects_requests_with_another_compatibility_date() -> None:
    """Require the source package's pinned schema for raw requests too."""
    link = StubEveLink(lambda request, index: successful_result(request, []))
    source = EsiSource(cast(EveLink, link))
    request = requests.market_history(region_id=1, type_id=2)
    request.compatibility_date = "latest"

    async def consume() -> None:
        async with source.fetch_many((request,)) as stream:
            await anext(stream)

    with pytest.raises(EsiInputError, match="compatibility date"):
        asyncio.run(consume())

    assert link.job is not None and link.job.submitted == []


def test_fetch_many_preserves_published_order_and_input_indices() -> None:
    """Do not sort results by input index or buffer the stream."""
    link = StubEveLink(
        lambda request, index: successful_result(
            request,
            [],
            input_index=1 - index,
        )
    )
    source = EsiSource(cast(EveLink, link))
    stream_requests = (
        requests.market_history(region_id=1, type_id=type_id) for type_id in (2, 3)
    )

    async def collect() -> list[int]:
        async with source.fetch_many(stream_requests) as stream:
            return [result.input_index async for result in stream]

    assert asyncio.run(collect()) == [1, 0]


def test_fetch_many_closes_job_when_consumer_raises() -> None:
    """Close the underlying job while propagating a caller exception."""
    link = StubEveLink(
        lambda request, index: successful_result(request, [], input_index=index)
    )
    source = EsiSource(cast(EveLink, link))

    async def consume() -> None:
        async with source.fetch_many(
            (requests.market_history(region_id=1, type_id=2),)
        ) as stream:
            await anext(stream)
            raise RuntimeError("consumer failed")

    with pytest.raises(RuntimeError, match="consumer failed"):
        asyncio.run(consume())

    assert link.job is not None and link.job.closed


def test_fetch_many_closes_job_when_consumer_is_cancelled() -> None:
    """Close the job and preserve cancellation when a consumer is cancelled."""
    link = StubEveLink(
        lambda request, index: successful_result(request, [], input_index=index)
    )
    source = EsiSource(cast(EveLink, link))
    ready = asyncio.Event()
    pending = asyncio.Event()

    async def consume() -> None:
        async with source.fetch_many(
            (
                requests.market_history(region_id=1, type_id=2),
                requests.market_history(region_id=1, type_id=3),
            )
        ) as stream:
            await anext(stream)
            ready.set()
            await pending.wait()

    async def run() -> None:
        task = asyncio.create_task(consume())
        await ready.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert link.job is not None and link.job.closed


def test_market_histories_yields_success_and_failure_outcomes() -> None:
    """Continue streaming after request and response-conversion failures."""

    def result_for(request: EsiRequest, index: int) -> EsiResult:
        if index == 1:
            return successful_result(request, [{"date": "invalid"}], input_index=index)
        if index == 2:
            return failed_result(request, input_index=index)
        return successful_result(request, [], input_index=index)

    source = EsiSource(cast(EveLink, StubEveLink(result_for)))

    async def collect() -> list[FetchOutcome[MarketHistoryResponse]]:
        outcomes = []
        async with source.market_histories(
            region_id=1,
            type_ids={2, 3, 4, 5},
        ) as stream:
            async for outcome in stream:
                outcomes.append(outcome)
        return outcomes

    outcomes = asyncio.run(collect())

    assert isinstance(outcomes[0], FetchSuccess)
    assert isinstance(outcomes[1], FetchFailure)
    assert isinstance(outcomes[1].error, EsiResponseValidationError)
    assert isinstance(outcomes[2], FetchFailure)
    assert isinstance(outcomes[2].error, EsiRequestError)
    assert isinstance(outcomes[3], FetchSuccess)


def test_market_histories_preserves_missing_correlation_as_failure() -> None:
    """Keep malformed raw results and report the absent identity explicitly."""

    def result_for(request: EsiRequest, index: int) -> EsiResult:
        result = successful_result(request, [], input_index=index)
        if index == 1:
            result.request = None
        return result

    source = EsiSource(cast(EveLink, StubEveLink(result_for)))

    async def collect() -> list[FetchOutcome[MarketHistoryResponse]]:
        async with source.market_histories(region_id=1, type_ids={2, 3}) as stream:
            return [outcome async for outcome in stream]

    outcomes = asyncio.run(collect())

    assert isinstance(outcomes[1], FetchFailure)
    assert isinstance(outcomes[1].error, EsiCorrelationError)
    assert outcomes[1].request_identity is None
    assert outcomes[1].raw_result.request is None


def test_single_endpoint_raises_typed_error_for_esi_failure() -> None:
    """Do not turn a failed response into a success-shaped result."""
    link = StubEveLink(lambda request, index: failed_result(request))
    source = EsiSource(cast(EveLink, link))

    with pytest.raises(EsiRequestError):
        asyncio.run(source.market_history(region_id=1, type_id=2))


def test_terminal_job_error_propagates_after_results() -> None:
    """Do not hide a job-level error after a request result."""
    error = EveLinkJobError(EsiError(code="job", message="job failed"))
    link = StubEveLink(
        lambda request, index: successful_result(request, [], input_index=index),
        terminal_error=error,
    )
    source = EsiSource(cast(EveLink, link))

    with pytest.raises(EveLinkJobError):
        asyncio.run(source.market_history(region_id=1, type_id=2))


def test_universe_names_hides_chunking_and_aggregates_metadata() -> None:
    """Return one complete result across request-limit chunks."""
    received_times = (
        datetime(2026, 11, 19, 12, tzinfo=UTC),
        datetime(2026, 11, 19, 13, tzinfo=UTC),
    )
    expiry_times = (
        datetime(2026, 11, 20, 12, tzinfo=UTC),
        datetime(2026, 11, 20, 11, tzinfo=UTC),
    )

    def result_for(request: EsiRequest, index: int) -> EsiResult:
        ids = request.request_body
        assert isinstance(ids, list)
        records = [
            {"id": item_id, "name": f"Name {item_id}", "category": "inventory_type"}
            for item_id in ids
            if item_id != 1001
        ]
        return successful_result(
            request,
            records,
            input_index=index,
            received_at=received_times[index],
            expires_at=expiry_times[index],
        )

    link = StubEveLink(result_for)
    source = EsiSource(cast(EveLink, link))

    result = asyncio.run(source.universe_names(ids=set(range(1, 1002))))

    assert result.requested_ids == list(range(1, 1002))
    assert len(result.names) == 1000
    assert result.metadata.received_at == "2026-11-19T13:00:00Z"
    assert result.metadata.expires_at == "2026-11-20T11:00:00Z"
    assert link.job is not None and link.job.closed
    request_bodies = [request.request_body for request in link.job.submitted]
    assert all(isinstance(body, list) for body in request_bodies)
    assert [len(body) for body in request_bodies if isinstance(body, list)] == [
        950,
        51,
    ]


def test_universe_names_applies_language_to_internal_requests() -> None:
    """Apply the selected language consistently to every hidden batch."""
    link = StubEveLink(
        lambda request, index: successful_result(
            request,
            [],
            input_index=index,
        )
    )
    source = EsiSource(cast(EveLink, link))

    asyncio.run(source.universe_names(ids={1}, language="de"))

    assert link.job is not None
    assert link.job.submitted[0].header_parameters == {"Accept-Language": "de"}


def test_universe_names_rejects_empty_ids_before_esi_request() -> None:
    """Reject empty lookup input rather than invent source metadata."""
    link = StubEveLink(lambda request, index: successful_result(request, []))
    source = EsiSource(cast(EveLink, link))

    with pytest.raises(EsiInputError, match="empty"):
        asyncio.run(source.universe_names(ids=set()))

    assert link.job is None


def test_universe_names_partial_failure_raises_aggregate_error() -> None:
    """Never return a partial aggregate when one internal request fails."""

    def result_for(request: EsiRequest, index: int) -> EsiResult:
        if index == 1:
            return failed_result(request, input_index=index)
        return successful_result(request, [], input_index=index)

    link = StubEveLink(result_for)
    source = EsiSource(cast(EveLink, link))

    with pytest.raises(UniverseNamesAggregateError) as exc_info:
        asyncio.run(source.universe_names(ids=set(range(1, 1002))))

    assert len(exc_info.value.failures) == 1
    assert exc_info.value.failures[0].raw_result.result == EsiFailure(
        error=EsiError(code="http_error", message="ESI request failed")
    )


def test_universe_names_aggregate_expiry_is_unknown_if_any_chunk_lacks_it() -> None:
    """Avoid claiming a complete expiry if a subresponse has none."""

    def result_for(request: EsiRequest, index: int) -> EsiResult:
        return successful_result(
            request,
            [],
            input_index=index,
            expires_at=None if index else datetime(2026, 11, 20, tzinfo=UTC),
        )

    source = EsiSource(cast(EveLink, StubEveLink(result_for)))

    result = asyncio.run(source.universe_names(ids=set(range(1, 1002))))

    assert result.metadata.expires_at is None
