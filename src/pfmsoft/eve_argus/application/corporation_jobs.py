"""Prepare and collect corporation industry-job reports from stored data."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from pfmsoft.eve_link import EveLink
from whenever import Instant

from pfmsoft.eve_argus.dynamic import read as dynamic_read
from pfmsoft.eve_argus.dynamic.models import (
    CorporationIndustryJobsDataset,
    CorporationIndustryJobsResponse,
)
from pfmsoft.eve_argus.eve_sde_msgspec import converters
from pfmsoft.eve_argus.eve_sde_msgspec.models import (
    IndustryActivitiesRecord,
    TypesRecord,
)
from pfmsoft.eve_argus.reports.corp_industry_jobs import (
    CorporationJobsReport,
    collect_corporation_jobs_report,
)
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static.derived_market_groups import DerivedMarketGroup
from pfmsoft.eve_argus.static.snapshot import open_snapshot


@dataclass(slots=True, kw_only=True, frozen=True)
class PreparedCorporationJobs:
    """Stored jobs and static records from one pinned release."""

    jobs: CorporationIndustryJobsDataset
    types: Mapping[int, TypesRecord]
    market_groups: Mapping[int, DerivedMarketGroup]
    industry_activities: Mapping[int, IndustryActivitiesRecord]
    static_release_id: str


def prepare_corporation_jobs(
    settings: EveArgusSettings,
    *,
    corporation_id: int,
    on_selected: Callable[[CorporationIndustryJobsResponse], None] | None = None,
) -> PreparedCorporationJobs:
    """Read the latest corporation jobs and release-pinned static data.

    The synchronous `on_selected` callback runs before job records are read,
    enabling output preflight. Its errors propagate and the snapshot closes.
    No ESI resource is initialized or network request made.

    Raises:
        ValueError: If the corporation ID, source snapshot, or static data is invalid.
    """
    if corporation_id <= 0:
        raise ValueError("Corporation ID must be positive.")
    with open_snapshot(settings) as static:
        responses = dynamic_read.corporation_industry_jobs_responses(
            static.dynamic_connection, corporation_id=corporation_id
        )
        if not responses:
            raise ValueError(
                f"No stored jobs snapshot for corporation {corporation_id}. Run "
                f"'eve-argus fetch corporation-jobs --corporation-id {corporation_id}' first."
            )
        latest = responses[0]
        if on_selected is not None:
            on_selected(latest)
        jobs = dynamic_read.corporation_industry_jobs(
            static.dynamic_connection, response_metadata_id=latest.response_metadata_id
        )
        market_groups = static.market_groups()
        types: dict[int, TypesRecord] = {}
        for key, record in static.records("types", converter=converters.types):
            if not isinstance(key, int):
                raise ValueError(f"Invalid static type key {key!r}.")
            types[key] = record
        activities: dict[int, IndustryActivitiesRecord] = {}
        for key, record in static.records(
            "industryActivities", converter=converters.industryActivities
        ):
            if not isinstance(key, int):
                raise ValueError(f"Invalid static industry activity key {key!r}.")
            activities[key] = record
        return PreparedCorporationJobs(
            jobs=jobs,
            types=types,
            market_groups=market_groups,
            industry_activities=activities,
            static_release_id=static.release_id,
        )


async def collect_prepared_corporation_jobs(
    prepared: PreparedCorporationJobs,
    *,
    esi_link: EveLink,
    generated_at: Instant | None = None,
    compatibility_date: str | None = None,
) -> CorporationJobsReport:
    """Enrich prepared data using a caller-owned link without writing files.

    Name lookup failures propagate. The caller owns the link's lifetime; the
    static lifecycle lock was released when preparation returned.
    """
    return await collect_corporation_jobs_report(
        jobs=prepared.jobs,
        types=prepared.types,
        market_groups=prepared.market_groups,
        industry_activities=prepared.industry_activities,
        static_release_id=prepared.static_release_id,
        esi_link=esi_link,
        generated_at=generated_at if generated_at is not None else Instant.now(),
        compatibility_date=compatibility_date,
    )
