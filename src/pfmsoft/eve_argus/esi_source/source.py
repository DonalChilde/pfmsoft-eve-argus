"""ESI request execution and endpoint-specific source operations."""

import asyncio
import traceback
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Iterable, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from itertools import batched

from pfmsoft.eve_link import (
    EsiRequest,
    EsiResult,
    EsiSuccess,
    EveLink,
    ProgressSnapshot,
)

from pfmsoft.eve_argus.esi_source import requests, responses
from pfmsoft.eve_argus.esi_source.constants import (
    ESI_COMPATIBILITY_DATE,
    UNIVERSE_NAMES_BATCH_SIZE,
)
from pfmsoft.eve_argus.esi_source.errors import (
    EsiCorrelationError,
    EsiInputError,
    EsiRequestError,
    EsiSourceError,
    ObserverError,
    UniverseNamesAggregateError,
)
from pfmsoft.eve_argus.esi_source.models import (
    CorporationBlueprintsResponse,
    CorporationIndustryJobsResponse,
    FetchFailure,
    FetchOutcome,
    FetchSuccess,
    MarketHistoryResponse,
    MarketPricesResponse,
    RegionMarketOrdersResponse,
    RegionMarketTypeIdsResponse,
    RequestIdentity,
    ResponseMetadata,
    SystemCostIndicesResponse,
    UniverseNames_Name,
    UniverseNamesResponse,
    UniverseTypeIdsResponse,
)
from pfmsoft.eve_argus.models.types import Language

type ProgressReporter = Callable[[ProgressSnapshot], None]

_PROGRESS_INTERVAL = 0.25


def _validated_requests(
    request_values: Iterable[EsiRequest],
) -> Iterator[EsiRequest]:
    for request in request_values:
        if not isinstance(request, EsiRequest):
            raise EsiInputError("fetch_many accepts only EsiRequest values.")
        if request.compatibility_date != ESI_COMPATIBILITY_DATE:
            raise EsiInputError(
                f"ESI requests must use compatibility date {ESI_COMPATIBILITY_DATE!r}."
            )
        yield request


def _format_timestamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


class EsiSource:
    """Execute ESI requests through an injected EveLink client."""

    def __init__(self, eve_link: EveLink) -> None:
        """Bind source operations to an application-configured EveLink."""
        self._eve_link = eve_link

    @asynccontextmanager
    async def fetch_many(
        self,
        request_values: Iterable[EsiRequest],
        *,
        on_progress: ProgressReporter | None = None,
    ) -> AsyncGenerator[AsyncIterator[EsiResult]]:
        """Stream raw results, optionally reporting sampled job progress.

        The synchronous reporter must be quick and nonblocking.
        """
        if on_progress is None:
            async with self._eve_link.run(_validated_requests(request_values)) as job:
                yield job.results()
            return

        owner = asyncio.current_task()
        assert owner is not None
        observer_error: ObserverError | None = None
        monitor_error: Exception | None = None
        terminal_error: Exception | None = None
        primary_error: BaseException | None = None
        monitor: asyncio.Task[None] | None = None
        exiting = False
        entered = False
        interrupted_by_monitor = False
        job = self._eve_link.run(_validated_requests(request_values))

        def report() -> None:
            nonlocal observer_error
            snapshot = job.progress
            try:
                on_progress(snapshot)
            except Exception as error:
                observer_error = ObserverError(error)
                raise observer_error from error

        async def sample() -> None:
            nonlocal interrupted_by_monitor, monitor_error
            while True:
                await asyncio.sleep(_PROGRESS_INTERVAL)
                try:
                    report()
                except Exception as error:
                    monitor_error = error
                    if not exiting:
                        interrupted_by_monitor = True
                        owner.cancel()
                    return

        try:
            async with job:
                entered = True
                report()
                monitor = asyncio.create_task(sample())
                try:
                    yield job.results()
                finally:
                    exiting = True
        except BaseException as error:
            primary_error = error
        finally:
            if monitor is not None:
                monitor.cancel()
                try:
                    await asyncio.gather(monitor, return_exceptions=True)
                except asyncio.CancelledError as error:
                    if primary_error is None:
                        primary_error = error
                    await asyncio.gather(monitor, return_exceptions=True)

        if interrupted_by_monitor:
            remaining_cancellations = owner.uncancel()
            if isinstance(primary_error, asyncio.CancelledError) and not (
                remaining_cancellations
            ):
                primary_error = None

        if (
            entered
            and monitor is not None
            and observer_error is None
            and monitor_error is None
        ):
            try:
                report()
            except Exception as error:
                terminal_error = error

        if primary_error is not None:
            additional_error = monitor_error or terminal_error or observer_error
            if additional_error is not None and primary_error is not additional_error:
                primary_error.add_note(
                    "Additional progress reporting failure:\n"
                    + "".join(traceback.format_exception(additional_error))
                )
            raise primary_error
        if monitor_error is not None:
            raise monitor_error
        if terminal_error is not None:
            raise terminal_error

    async def fetch_raw(
        self, request: EsiRequest, *, on_progress: ProgressReporter | None = None
    ) -> EsiResult:
        """Consume a complete single-request job and return its raw result."""
        result: EsiResult | None = None
        async with self.fetch_many((request,), on_progress=on_progress) as results:
            async for current in results:
                if result is not None:
                    raise EsiSourceError(
                        "Expected one ESI result for a single request."
                    )
                result = current
        if result is None:
            raise EsiSourceError("EveLink completed without an ESI result.")
        return result

    async def market_history(
        self,
        *,
        region_id: int,
        type_id: int,
        language: Language | None = None,
    ) -> MarketHistoryResponse:
        """Fetch and validate market history for one region and type."""
        result = await self.fetch_raw(
            requests.market_history(
                region_id=region_id,
                type_id=type_id,
                language=language,
            )
        )
        return responses.market_history(result)

    @asynccontextmanager
    async def market_histories(
        self,
        *,
        region_id: int,
        type_ids: set[int],
        language: Language | None = None,
        on_progress: ProgressReporter | None = None,
    ) -> AsyncGenerator[AsyncIterator[FetchOutcome[MarketHistoryResponse]]]:
        """Stream validated market histories and individual request failures."""
        requests._positive_id(region_id, "Region")
        for type_id in type_ids:
            requests._positive_id(type_id, "Type")
        request_stream = (
            requests.market_history(
                region_id=region_id,
                type_id=type_id,
                language=language,
            )
            for type_id in sorted(type_ids)
        )
        async with self.fetch_many(request_stream, on_progress=on_progress) as results:
            yield self._market_history_outcomes(results)

    async def _market_history_outcomes(
        self, results: AsyncIterator[EsiResult]
    ) -> AsyncIterator[FetchOutcome[MarketHistoryResponse]]:
        async for result in results:
            identity: RequestIdentity | None = None
            try:
                identity = responses.request_identity(
                    result, "GetMarketsRegionIdHistory"
                )
                value = responses.market_history(result)
            except EsiSourceError as error:
                yield FetchFailure(
                    raw_result=result,
                    error=error,
                    request_identity=identity,
                )
            else:
                yield FetchSuccess(
                    value=value,
                    raw_result=result,
                    request_identity=identity,
                )

    async def system_cost_indices(
        self,
        *,
        language: Language | None = None,
    ) -> SystemCostIndicesResponse:
        """Fetch and validate system industry cost indices."""
        result = await self.fetch_raw(requests.system_cost_indices(language=language))
        return responses.system_cost_indices(result)

    async def region_market_orders(
        self,
        *,
        region_id: int,
        language: Language | None = None,
    ) -> RegionMarketOrdersResponse:
        """Fetch and validate market orders for a region."""
        result = await self.fetch_raw(
            requests.region_market_orders(region_id=region_id, language=language)
        )
        return responses.region_market_orders(result)

    async def markets_prices(
        self,
        *,
        language: Language | None = None,
    ) -> MarketPricesResponse:
        """Fetch and validate global market prices."""
        result = await self.fetch_raw(requests.markets_prices(language=language))
        return responses.markets_prices(result)

    async def universe_names(
        self,
        *,
        ids: set[int],
        language: Language | None = None,
    ) -> UniverseNamesResponse:
        """Fetch, validate, and aggregate all requested universe names."""
        if not ids:
            raise EsiInputError("Universe-name ID set must not be empty.")
        requested_ids = sorted(ids)
        for item_id in requested_ids:
            requests._positive_id(item_id, "Universe name")

        request_stream = (
            requests._universe_names(list(chunk), language=language)
            for chunk in batched(requested_ids, UNIVERSE_NAMES_BATCH_SIZE, strict=False)
        )
        names: list[UniverseNames_Name] = []
        failures: list[FetchFailure] = []
        seen_ids: set[int] = set()
        latest_received_at: datetime | None = None
        earliest_expires_at: datetime | None = None
        all_expiries_known = True
        last_result: EsiResult | None = None

        async with self.fetch_many(request_stream) as results:
            async for result in results:
                last_result = result
                identity: RequestIdentity | None = None
                try:
                    identity = responses.request_identity(result, "PostUniverseNames")
                    if (
                        not isinstance(result.input_index, int)
                        or isinstance(result.input_index, bool)
                        or not 0
                        <= result.input_index
                        < (len(requested_ids) + UNIVERSE_NAMES_BATCH_SIZE - 1)
                        // UNIVERSE_NAMES_BATCH_SIZE
                    ):
                        raise EsiCorrelationError(
                            result,
                            "Universe-name result has an invalid input index.",
                        )
                    expected_ids = requested_ids[
                        result.input_index * UNIVERSE_NAMES_BATCH_SIZE : (
                            result.input_index + 1
                        )
                        * UNIVERSE_NAMES_BATCH_SIZE
                    ]
                    if not expected_ids:
                        raise EsiCorrelationError(
                            result,
                            "Universe-name result has an invalid input index.",
                        )
                    response = responses.universe_names(result)
                    if response.requested_ids != expected_ids:
                        raise EsiCorrelationError(
                            result,
                            "Universe-name result IDs do not match its input index.",
                        )
                    if seen_ids.intersection(response.requested_ids):
                        raise EsiCorrelationError(
                            result,
                            "Universe-name results contain duplicate requested IDs.",
                        )
                except EsiSourceError as error:
                    failures.append(
                        FetchFailure(
                            raw_result=result,
                            error=error,
                            request_identity=identity,
                        )
                    )
                    continue

                seen_ids.update(response.requested_ids)
                names.extend(response.names)
                if not isinstance(result.result, EsiSuccess):
                    raise EsiRequestError(result, "PostUniverseNames")
                success = result.result
                if success.received_at is not None:
                    if (
                        latest_received_at is None
                        or success.received_at > latest_received_at
                    ):
                        latest_received_at = success.received_at
                if success.expires_at is None:
                    all_expiries_known = False
                elif (
                    earliest_expires_at is None
                    or success.expires_at < earliest_expires_at
                ):
                    earliest_expires_at = success.expires_at

        if failures:
            raise UniverseNamesAggregateError(tuple(failures))
        if seen_ids != set(requested_ids):
            if last_result is not None:
                failures.append(
                    FetchFailure(
                        raw_result=last_result,
                        error=EsiCorrelationError(
                            last_result,
                            "Universe-name results did not cover all requested IDs.",
                        ),
                        request_identity=None,
                    )
                )
            raise UniverseNamesAggregateError(
                tuple(failures),
                detail="Universe-name results did not cover all requested IDs.",
            )
        if latest_received_at is None:
            raise UniverseNamesAggregateError(
                (),
                detail="Universe-name results did not contain receipt timestamps.",
            )

        return UniverseNamesResponse(
            metadata=ResponseMetadata(
                received_at=_format_timestamp(latest_received_at),
                expires_at=(
                    _format_timestamp(earliest_expires_at)
                    if all_expiries_known and earliest_expires_at is not None
                    else None
                ),
            ),
            requested_ids=requested_ids,
            names=names,
        )

    async def corporation_industry_jobs(
        self,
        *,
        corporation_id: int,
        character_id: int,
        credential_name: str,
        language: Language | None = None,
    ) -> CorporationIndustryJobsResponse:
        """Fetch and validate industry jobs for one corporation."""
        result = await self.fetch_raw(
            requests.corporation_industry_jobs(
                corporation_id=corporation_id,
                character_id=character_id,
                credential_name=credential_name,
                language=language,
            )
        )
        return responses.corporation_industry_jobs(result)

    async def corporation_blueprints(
        self,
        *,
        corporation_id: int,
        character_id: int,
        credential_name: str,
        language: Language | None = None,
    ) -> CorporationBlueprintsResponse:
        """Fetch and validate blueprints for one corporation."""
        result = await self.fetch_raw(
            requests.corporation_blueprints(
                corporation_id=corporation_id,
                character_id=character_id,
                credential_name=credential_name,
                language=language,
            )
        )
        return responses.corporation_blueprints(result)

    async def universe_type_ids(
        self,
        *,
        language: Language | None = None,
    ) -> UniverseTypeIdsResponse:
        """Fetch and validate all universe type IDs."""
        result = await self.fetch_raw(requests.universe_type_ids(language=language))
        return responses.universe_type_ids(result)

    async def market_types(
        self,
        *,
        region_id: int,
        language: Language | None = None,
        on_progress: ProgressReporter | None = None,
    ) -> RegionMarketTypeIdsResponse:
        """Fetch and validate market type IDs for one region."""
        result = await self.fetch_raw(
            requests.market_types(region_id=region_id, language=language),
            on_progress=on_progress,
        )
        return responses.market_types(result)
