"""Fetch and update corporation blueprints when stored data expires."""

from functools import partial
from sqlite3 import Connection

from pfmsoft.eve_link import EsiResult, EveLink

from pfmsoft.eve_argus.dynamic import read, write
from pfmsoft.eve_argus.dynamic.models import CorporationBlueprintsResponse
from pfmsoft.eve_argus.esi import fetch as EsiFetch
from pfmsoft.eve_argus.esi import validate as EsiValidate
from pfmsoft.eve_argus.fetch_esi.update import UpdateResult, update_if_expired
from pfmsoft.eve_argus.models.types import Language

type CorporationBlueprintsUpdateResult = UpdateResult[CorporationBlueprintsResponse]


def _current_state(
    connection: Connection, *, corporation_id: int
) -> CorporationBlueprintsResponse | None:
    """Return the latest stored blueprints response for a corporation."""
    responses = read.corporation_blueprints_responses(
        connection, corporation_id=corporation_id
    )
    return responses[0] if responses else None


def _store(connection: Connection, response: EsiResult) -> None:
    """Validate and write a blueprints response."""
    blueprints = EsiValidate.corporation_blueprints(response)
    write.corporation_blueprints(connection, blueprints=blueprints)


async def update_corporation_blueprints(
    esi_link: EveLink,
    connection: Connection,
    *,
    corporation_id: int,
    character_id: int,
    credential_name: str,
    compatibility_date: str | None = None,
    language: Language | None = None,
) -> CorporationBlueprintsUpdateResult:
    """Update corporation blueprints when their stored response has expired.

    Args:
        esi_link: ESI link instance.
        connection: Dynamic database connection.
        corporation_id: Corporation whose blueprints are being updated.
        character_id: Character authorized to access the corporation endpoint.
        credential_name: ESI credential authorized for that character.
        compatibility_date: Optional ESI compatibility date.
        language: Optional ESI response language.
    """
    return await update_if_expired(
        read_current=partial(_current_state, connection, corporation_id=corporation_id),
        fetch=partial(
            EsiFetch.corporation_blueprints,
            esi_link,
            corporation_id=corporation_id,
            character_id=character_id,
            credential_name=credential_name,
            compatibility_date=compatibility_date,
            language=language,
        ),
        store=partial(_store, connection),
    )
