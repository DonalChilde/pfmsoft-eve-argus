"""Eve Argus public interface."""

import logging
import sqlite3
from time import perf_counter_ns
from types import TracebackType
from typing import Self

from pfmsoft.eve_link import EveLink, create_eve_link

from pfmsoft.eve_argus.dynamic.util import (
    load_table_definitions as load_argus_dynamic_table_definitions,
)
from pfmsoft.eve_argus.helpers.connection_helpers import create_read_write_connection
from pfmsoft.eve_argus.market_history.util import (
    load_table_definitions as load_history_table_definitions,
)
from pfmsoft.eve_argus.settings import EveArgusSettings

logger = logging.getLogger(__name__)


class EveArgusResources:
    def __init__(self, settings: EveArgusSettings) -> None:
        """Initialize the EveArgus instance."""
        self._settings = settings
        self._esi_link: EveLink | None = None
        self._argus_dynamic_db_connection: sqlite3.Connection | None = None
        self._history_db_connection: sqlite3.Connection | None = None

    async def __aenter__(self) -> Self:
        """Enter the async context manager."""
        logger.info("Acquiring EveArgus resources")
        start = perf_counter_ns()
        self._esi_link = await create_eve_link(self._settings.eve_link_settings)
        await self._esi_link.__aenter__()
        self._argus_dynamic_db_connection = create_read_write_connection(
            self._settings.argus_dynamic_database,
            init_sql=load_argus_dynamic_table_definitions(),
        )
        self._history_db_connection = create_read_write_connection(
            self._settings.market_history_database,
            init_sql=load_history_table_definitions(),
        )
        end = perf_counter_ns()
        seconds = f"{(end - start) / 1_000_000_000:.6f} s"
        logger.info("Acquired EveArgus resources in %s", seconds)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Exit the async context manager."""
        if self._esi_link is not None:
            await self._esi_link.__aexit__(exc_type, exc_value, traceback)
            self._esi_link = None
        if self._argus_dynamic_db_connection is not None:
            self._argus_dynamic_db_connection.close()
            self._argus_dynamic_db_connection = None
        if self._history_db_connection is not None:
            self._history_db_connection.close()
            self._history_db_connection = None

    @property
    def esi_link(self) -> EveLink:
        """Get the EveLink instance."""
        if self._esi_link is None:
            raise RuntimeError(
                "EveArgusResources is not initialized. Use 'async with' to initialize."
            )
        return self._esi_link

    @property
    def argus_dynamic_db_connection(self) -> sqlite3.Connection:
        """Get the Argus dynamic database connection."""
        if self._argus_dynamic_db_connection is None:
            raise RuntimeError(
                "EveArgusResources is not initialized. Use 'async with' to initialize."
            )
        return self._argus_dynamic_db_connection

    @property
    def market_history_db_connection(self) -> sqlite3.Connection:
        """Get the market history database connection."""
        if self._history_db_connection is None:
            raise RuntimeError(
                "EveArgusResources is not initialized. Use 'async with' to initialize."
            )
        return self._history_db_connection


__all__ = ["EveArgusResources"]
