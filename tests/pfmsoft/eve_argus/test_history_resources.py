"""Regression tests for market-history resource initialization."""

import asyncio
import sqlite3
from unittest.mock import AsyncMock, Mock

import pytest


def test_resources_initialize_history_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """Resource startup loads the active history schema without network access."""
    from pfmsoft.eve_argus import eve_argus

    settings = Mock()
    simple_requests = Mock()
    esi_link = Mock()
    esi_link.__aenter__ = AsyncMock()
    esi_link.__aexit__ = AsyncMock()
    simple_requests.esi_link_factory.return_value = esi_link
    monkeypatch.setattr(eve_argus, "SimpleRequests", Mock(return_value=simple_requests))
    static_store = Mock(side_effect=AssertionError("Static store must not be opened"))
    monkeypatch.setattr(eve_argus, "StaticStore", static_store)

    def create_connection(
        path: object, *, init_sql: str | None = None
    ) -> sqlite3.Connection:
        connection = sqlite3.connect(":memory:")
        if init_sql is not None:
            connection.executescript(init_sql)
        return connection

    monkeypatch.setattr(eve_argus, "create_read_write_connection", create_connection)

    async def check_resources() -> None:
        async with eve_argus.EveArgusResources(settings) as resources:
            connection = resources.market_history_db_connection
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            assert {"market_history", "market_history_response"} <= tables
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connection.execute("SELECT 1")

    asyncio.run(check_resources())
    esi_link.__aenter__.assert_awaited_once()
    esi_link.__aexit__.assert_awaited_once()
    static_store.assert_not_called()


def test_legacy_static_connection_is_opened_only_on_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unmigrated consumers can still access and close their static connection."""
    from pfmsoft.eve_argus import eve_argus

    settings = Mock()
    simple_requests = Mock()
    esi_link = Mock()
    esi_link.__aenter__ = AsyncMock()
    esi_link.__aexit__ = AsyncMock()
    simple_requests.esi_link_factory.return_value = esi_link
    monkeypatch.setattr(eve_argus, "SimpleRequests", Mock(return_value=simple_requests))
    store = Mock()
    factory = Mock(return_value=store)
    monkeypatch.setattr(eve_argus, "StaticStore", factory)

    def create_connection(
        path: object, *, init_sql: str | None = None
    ) -> sqlite3.Connection:
        return sqlite3.connect(":memory:")

    monkeypatch.setattr(eve_argus, "create_read_write_connection", create_connection)

    async def check_resources() -> None:
        resources = eve_argus.EveArgusResources(settings)
        with pytest.raises(RuntimeError, match="not initialized"):
            _ = resources.argus_static_db_connection
        async with resources:
            factory.assert_not_called()
            connection = resources.argus_static_db_connection
            assert resources.argus_static_db_connection is connection
            factory.assert_called_once_with(store_path=settings.static_database_store)
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connection.execute("SELECT 1")
        with pytest.raises(RuntimeError, match="not initialized"):
            _ = resources.argus_static_db_connection

    asyncio.run(check_resources())
