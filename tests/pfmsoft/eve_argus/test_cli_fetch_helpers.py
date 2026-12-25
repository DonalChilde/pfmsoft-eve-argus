"""Tests for shared fetch command helpers."""

from io import StringIO
from types import SimpleNamespace

import pytest
import typer
from rich.console import Console

from pfmsoft.eve_argus.cli.fetch._helpers import (
    report_update_result,
    resolve_corporation_arguments,
)
from pfmsoft.eve_argus.dynamic.models import ResponseMetadata
from pfmsoft.eve_argus.fetch_esi.update import UpdateResult, UpdateStatus


def test_fetch_job_returns_result_and_closes() -> None:
    """Fetches consume and close the job rather than returning its iterator."""
    import asyncio
    from unittest.mock import Mock

    from pfmsoft.eve_link import EsiResult, EsiSuccess

    from pfmsoft.eve_argus.esi.fetch import markets_prices

    expected = EsiResult(
        input_index=0,
        request={"operation_id": "GetMarketsPrices"},
        result=EsiSuccess(
            data=[],
            http_status=200,
            received_at=None,
            expires_at=None,
            cache_status="miss",
        ),
    )
    closed = False

    class Job:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            nonlocal closed
            closed = True

        async def results(self):
            yield expected

    link = Mock()
    link.run.return_value = Job()
    assert asyncio.run(markets_prices(link)) is expected
    assert closed
    assert link.run.call_args.args[0].operation_id == "GetMarketsPrices"


def test_authenticated_fetch_uses_credential_name_and_compatibility_date() -> None:
    """Corporation jobs submit name-based authorization to eve-link."""
    import asyncio
    from unittest.mock import Mock

    from pfmsoft.eve_link import EsiError, EsiFailure, EsiResult

    from pfmsoft.eve_argus.esi.fetch import corporation_industry_jobs

    failure = EsiResult(
        input_index=0,
        request=None,
        result=EsiFailure(error=EsiError(code="auth", message="Not authorized")),
    )

    class Job:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def results(self):
            yield failure

    link = Mock()
    link.run.return_value = Job()
    assert (
        asyncio.run(
            corporation_industry_jobs(
                link,
                corporation_id=10,
                character_id=20,
                credential_name="pilot",
                compatibility_date="2026-01-01",
            )
        )
        is failure
    )
    request = link.run.call_args.args[0]
    assert request.authorization.credential_name == "pilot"
    assert request.authorization.character_id == 20
    assert request.compatibility_date == "2026-01-01"
    assert request.query_parameters == {"include_completed": True}


def test_market_history_job_persists_and_respects_expiry() -> None:
    """A successful job stores correlated data and skips the next fresh fetch."""
    import asyncio
    import sqlite3
    from datetime import UTC, datetime
    from unittest.mock import Mock

    import msgspec
    from pfmsoft.eve_link import EsiResult, EsiSuccess

    from pfmsoft.eve_argus.fetch_esi.market_history import update_market_history
    from pfmsoft.eve_argus.market_history.util import load_table_definitions

    class Job:
        def __init__(self, request):
            self.request = request

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def results(self):
            yield EsiResult(
                input_index=0,
                request=msgspec.to_builtins(self.request),
                result=EsiSuccess(
                    data=[],
                    http_status=200,
                    received_at=datetime(2026, 1, 1, tzinfo=UTC),
                    expires_at=datetime(2999, 1, 1, tzinfo=UTC),
                    cache_status="miss",
                ),
            )

    link = Mock()
    link.run.side_effect = Job
    with sqlite3.connect(":memory:") as connection:
        connection.executescript(load_table_definitions())
        first = asyncio.run(
            update_market_history(link, connection, region_id=10, type_id=20)
        )
        second = asyncio.run(
            update_market_history(link, connection, region_id=10, type_id=20)
        )
    assert first.status is UpdateStatus.UPDATED
    assert first.new_state.received_at == "2026-01-01T00:00:00Z"
    assert first.new_state.expires_at == "2999-01-01T00:00:00Z"
    assert second.status is UpdateStatus.SKIPPED
    link.run.assert_called_once()


def test_failed_job_keeps_existing_state_and_reason() -> None:
    """A failed result is reported without invoking the storage callback."""
    import asyncio
    from unittest.mock import Mock

    from pfmsoft.eve_link import EsiError, EsiFailure, EsiResult

    from pfmsoft.eve_argus.fetch_esi.update import update_if_expired

    failure = EsiResult(
        input_index=0,
        request=None,
        result=EsiFailure(error=EsiError(code="http", message="ESI unavailable")),
    )

    async def fetch():
        return failure

    store = Mock()
    outcome = asyncio.run(
        update_if_expired(read_current=lambda: None, fetch=fetch, store=store)
    )
    assert outcome.status is UpdateStatus.FAILED
    assert outcome.failure_message == "ESI unavailable"
    store.assert_not_called()


def test_universe_names_batches_requests_and_consumes_all_results() -> None:
    """Names are batched within ESI's body limit and all results are returned."""
    import asyncio
    from unittest.mock import Mock

    from pfmsoft.eve_link import EsiResult, EsiSuccess

    from pfmsoft.eve_argus.esi.fetch import universe_names

    expected = [
        EsiResult(
            input_index=index,
            request={},
            result=EsiSuccess(
                data=[],
                http_status=200,
                received_at=None,
                expires_at=None,
                cache_status="miss",
            ),
        )
        for index in range(2)
    ]

    class Job:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def results(self):
            for result in expected:
                yield result

    link = Mock()
    link.run.return_value = Job()
    assert (
        asyncio.run(universe_names(link, ids=set(range(951)), language="de"))
        == expected
    )
    requests = link.run.call_args.args[0]
    assert [len(request.request_body) for request in requests] == [950, 1]
    assert all(
        request.header_parameters == {"Accept-Language": "de"} for request in requests
    )
    link.reset_mock()
    assert asyncio.run(universe_names(link, ids=set())) == []
    link.run.assert_not_called()
    with pytest.raises(ValueError, match="language"):
        asyncio.run(universe_names(link, ids={1}, language="invalid"))  # ty: ignore[invalid-argument-type]
    link.run.assert_not_called()


def test_market_orders_include_requested_language(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Include the selected language in the Eve-Link request."""
    import asyncio
    from unittest.mock import AsyncMock, Mock

    from pfmsoft.eve_argus.esi import fetch

    run = AsyncMock()
    monkeypatch.setattr(fetch, "_run", run)
    asyncio.run(fetch.region_market_orders(Mock(), region_id=42, language="de"))
    assert run.await_args is not None
    request = run.await_args.args[1]
    assert request.header_parameters == {"Accept-Language": "de"}


@pytest.mark.parametrize(
    ("name", "kwargs"),
    [
        ("market_history", {"region_id": 42, "type_id": 34}),
        ("market_types", {"region_id": 42}),
        ("markets_prices", {}),
        ("system_cost_indices", {}),
        ("universe_type_ids", {}),
        (
            "corporation_blueprints",
            {"corporation_id": 7, "character_id": 8, "credential_name": "test"},
        ),
        (
            "corporation_industry_jobs",
            {"corporation_id": 7, "character_id": 8, "credential_name": "test"},
        ),
    ],
)
def test_esi_requests_include_language(
    monkeypatch: pytest.MonkeyPatch, name: str, kwargs: dict[str, int | str]
) -> None:
    """Include the selected language in ESI requests."""
    import asyncio
    from unittest.mock import AsyncMock, Mock

    from pfmsoft.eve_argus.esi import fetch

    run = AsyncMock()
    monkeypatch.setattr(fetch, "_run", run)
    asyncio.run(getattr(fetch, name)(Mock(), **kwargs, language="de"))
    assert run.await_args is not None
    assert run.await_args.args[1].header_parameters == {"Accept-Language": "de"}


def test_job_terminal_failure_is_not_hidden_by_result() -> None:
    """A job-level failure after a result propagates to the caller."""
    import asyncio
    from unittest.mock import Mock

    from pfmsoft.eve_link import EsiError, EsiResult, EsiSuccess, EveLinkJobError

    from pfmsoft.eve_argus.esi.fetch import markets_prices

    class Job:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def results(self):
            yield EsiResult(
                input_index=0,
                request={},
                result=EsiSuccess(
                    data=[],
                    http_status=200,
                    received_at=None,
                    expires_at=None,
                    cache_status="miss",
                ),
            )
            raise EveLinkJobError(EsiError(code="job", message="job failed"))

    link = Mock()
    link.run.return_value = Job()
    with pytest.raises(EveLinkJobError):
        asyncio.run(markets_prices(link))


def test_resolve_corporation_arguments_prefers_explicit_values() -> None:
    """Explicit corporation command arguments should override configured defaults."""
    default_credential_name = "default"
    explicit_credential_name = "explicit"
    settings = SimpleNamespace(
        corporation_id=100,
        character_id=200,
        credential_name=default_credential_name,
    )

    result = resolve_corporation_arguments(
        settings=settings,  # type: ignore[arg-type]
        corporation_id=0,
        character_id=300,
        credential_name=explicit_credential_name,
    )

    assert result == (0, 300, explicit_credential_name)


def test_resolve_corporation_arguments_uses_defaults() -> None:
    """Missing corporation command arguments should use configured defaults."""
    credential_name = "default"
    settings = SimpleNamespace(
        corporation_id=100,
        character_id=200,
        credential_name=credential_name,
    )

    result = resolve_corporation_arguments(
        settings=settings,  # type: ignore[arg-type]
        corporation_id=None,
        character_id=None,
        credential_name=None,
    )

    assert result == (100, 200, credential_name)


def test_resolve_corporation_arguments_requires_credential() -> None:
    """The command should explain when no credential name is configured."""
    settings = SimpleNamespace(
        corporation_id=100, character_id=200, credential_name=None
    )

    with pytest.raises(typer.BadParameter, match="--credential-name"):
        resolve_corporation_arguments(
            settings=settings,  # type: ignore[arg-type]
            corporation_id=None,
            character_id=None,
            credential_name=None,
        )


def test_report_update_result_reports_success() -> None:
    """Successful updates should report storage and return the new response."""
    output = StringIO()
    response = ResponseMetadata(
        response_metadata_id=1,
        received_at="2026-10-17T00:00:00Z",
        expires_at=None,
        argus_expires_at=None,
    )
    result = UpdateResult(
        status=UpdateStatus.UPDATED,
        previous_state=None,
        new_state=response,
    )

    actual = report_update_result(
        result,
        messenger=Console(file=output),
        dataset_name="market prices",
    )

    assert actual is response
    assert "Fetched and stored market prices." in output.getvalue()
    assert "expiration is unavailable" in output.getvalue()


def test_report_update_result_reports_cached_response() -> None:
    """Skipped updates should report that the stored response remains current."""
    output = StringIO()
    response = ResponseMetadata(
        response_metadata_id=1,
        received_at="2026-10-17T00:00:00Z",
        expires_at=None,
        argus_expires_at=None,
    )
    result = UpdateResult(
        status=UpdateStatus.SKIPPED,
        previous_state=response,
    )

    actual = report_update_result(
        result,
        messenger=Console(file=output),
        dataset_name="market prices",
    )

    assert actual is response
    assert "Using cached market prices" in output.getvalue()
    assert "stored dataset for market prices is already current" in output.getvalue()


def test_report_update_result_exits_for_failed_update() -> None:
    """Failed updates should print the failure and return a nonzero CLI exit."""
    output = StringIO()
    result = UpdateResult[ResponseMetadata](
        status=UpdateStatus.FAILED,
        previous_state=None,
        failure_message="ESI unavailable",
    )

    with pytest.raises(typer.Exit) as error:
        report_update_result(
            result,
            messenger=Console(file=output),
            dataset_name="market prices",
        )

    assert error.value.exit_code == 1
    assert "ESI unavailable" in output.getvalue()
