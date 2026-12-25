"""Reusable updates of universe and corporation snapshots.

Callers own entered resources and must inspect the update status and response:
an update may fail or report success without a response. Counts are read only
for an updated response. Optional callbacks run synchronously before that read;
callback errors propagate.
"""

from collections.abc import Callable
from dataclasses import dataclass

from pfmsoft.eve_argus.dynamic import read
from pfmsoft.eve_argus.dynamic.models import (
    CorporationBlueprintsResponse,
    CorporationIndustryJobsResponse,
    MarketsPricesResponse,
    ResponseMetadata,
    SystemCostIndicesResponse,
)
from pfmsoft.eve_argus.eve_argus import EveArgusResources
from pfmsoft.eve_argus.fetch_esi import (
    update_corporation_blueprints,
    update_corporation_industry_jobs,
    update_markets_prices,
    update_system_cost_indices,
)
from pfmsoft.eve_argus.fetch_esi.update import UpdateResult, UpdateStatus
from pfmsoft.eve_argus.models.types import Language


@dataclass(slots=True, kw_only=True, frozen=True)
class SnapshotFetchResult[T: ResponseMetadata]:
    """Update outcome and count of newly stored records, if available."""

    update: UpdateResult[T]
    record_count: int | None


def _finish[T: ResponseMetadata](
    update: UpdateResult[T],
    *,
    on_update: Callable[[UpdateResult[T]], None] | None,
    count: Callable[[int], int],
) -> SnapshotFetchResult[T]:
    if on_update is not None:
        on_update(update)
    record_count = (
        count(update.new_state.response_metadata_id)
        if update.status is UpdateStatus.UPDATED and update.new_state is not None
        else None
    )
    return SnapshotFetchResult(update=update, record_count=record_count)


async def fetch_markets_prices(
    resources: EveArgusResources,
    *,
    compatibility_date: str | None = None,
    language: Language | None = None,
    on_update: Callable[[UpdateResult[MarketsPricesResponse]], None] | None = None,
) -> SnapshotFetchResult[MarketsPricesResponse]:
    """Update universe market prices using caller-owned, entered resources."""
    connection = resources.argus_dynamic_db_connection
    update = await update_markets_prices(
        resources.esi_link,
        connection,
        compatibility_date=compatibility_date,
        language=language,
    )
    return _finish(
        update,
        on_update=on_update,
        count=lambda response_id: len(
            read.markets_prices(connection, response_metadata_id=response_id).records
        ),
    )


async def fetch_industry_systems(
    resources: EveArgusResources,
    *,
    compatibility_date: str | None = None,
    language: Language | None = None,
    on_update: Callable[[UpdateResult[SystemCostIndicesResponse]], None] | None = None,
) -> SnapshotFetchResult[SystemCostIndicesResponse]:
    """Update industry system indices using caller-owned, entered resources."""
    connection = resources.argus_dynamic_db_connection
    update = await update_system_cost_indices(
        resources.esi_link,
        connection,
        compatibility_date=compatibility_date,
        language=language,
    )
    return _finish(
        update,
        on_update=on_update,
        count=lambda response_id: len(
            read.system_cost_indices(
                connection, response_metadata_id=response_id
            ).records
        ),
    )


async def fetch_corporation_blueprints(
    resources: EveArgusResources,
    *,
    corporation_id: int,
    character_id: int,
    credential_name: str,
    compatibility_date: str | None = None,
    language: Language | None = None,
    on_update: Callable[[UpdateResult[CorporationBlueprintsResponse]], None]
    | None = None,
) -> SnapshotFetchResult[CorporationBlueprintsResponse]:
    """Update corporation blueprints using caller-owned, entered resources."""
    connection = resources.argus_dynamic_db_connection
    update = await update_corporation_blueprints(
        resources.esi_link,
        connection,
        corporation_id=corporation_id,
        character_id=character_id,
        credential_name=credential_name,
        compatibility_date=compatibility_date,
        language=language,
    )
    return _finish(
        update,
        on_update=on_update,
        count=lambda response_id: len(
            read.corporation_blueprints(
                connection, response_metadata_id=response_id
            ).records
        ),
    )


async def fetch_corporation_jobs(
    resources: EveArgusResources,
    *,
    corporation_id: int,
    character_id: int,
    credential_name: str,
    compatibility_date: str | None = None,
    language: Language | None = None,
    on_update: Callable[[UpdateResult[CorporationIndustryJobsResponse]], None]
    | None = None,
) -> SnapshotFetchResult[CorporationIndustryJobsResponse]:
    """Update corporation jobs using caller-owned, entered resources."""
    connection = resources.argus_dynamic_db_connection
    update = await update_corporation_industry_jobs(
        resources.esi_link,
        connection,
        corporation_id=corporation_id,
        character_id=character_id,
        credential_name=credential_name,
        compatibility_date=compatibility_date,
        language=language,
    )
    return _finish(
        update,
        on_update=on_update,
        count=lambda response_id: len(
            read.corporation_industry_jobs(
                connection, response_metadata_id=response_id
            ).records
        ),
    )
