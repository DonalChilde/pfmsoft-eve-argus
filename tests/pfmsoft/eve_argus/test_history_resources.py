"""Regression tests for market-history resource initialization."""

import asyncio
import sqlite3
from unittest.mock import AsyncMock, Mock

import pytest


def test_resources_initialize_history_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """Resource startup loads the active history schema without network access."""
    from pfmsoft.eve_argus import eve_argus

    settings = Mock(
        spec_set=[
            "eve_link_settings",
            "compatibility_date",
            "argus_dynamic_database",
            "market_history_database",
        ]
    )
    esi_link = Mock()
    esi_link.__aenter__ = AsyncMock()
    esi_link.__aexit__ = AsyncMock()
    create_link = AsyncMock(return_value=esi_link)
    monkeypatch.setattr(eve_argus, "create_eve_link", create_link)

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
            assert "argus_static_db_connection" not in vars(type(resources))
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
    create_link.assert_awaited_once_with(settings.eve_link_settings)
    esi_link.__aenter__.assert_awaited_once()
    esi_link.__aexit__.assert_awaited_once()
