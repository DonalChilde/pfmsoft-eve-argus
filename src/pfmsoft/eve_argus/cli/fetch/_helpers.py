"""Shared helpers for fetch commands."""

from math import ceil

import typer
from rich.console import Console
from whenever import Instant

from pfmsoft.eve_argus.fetch_esi.update import Expirable, UpdateResult, UpdateStatus
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static.market_paths import LegacyPublishedMarketType
from pfmsoft.eve_argus.static.models import TypeRecord


def report_market_history_failure(
    *,
    messenger: Console,
    region_label: str,
    type_id: int,
    type_record: LegacyPublishedMarketType | TypeRecord | None,
    failure_message: str | None,
) -> None:
    """Report a history failure with static type details when available."""
    type_name = (
        type_record.name
        if isinstance(type_record, TypeRecord)
        else type_record.name.en
        if type_record is not None
        else "Unknown type"
    )
    status = (
        ", Not Published"
        if type_record is not None and type_record.published is False
        else ""
    )
    messenger.print(
        f"Failed: {region_label}, {type_name} ({type_id}){status}. "
        f"Error Message: {failure_message or 'Update failed.'}",
        markup=False,
    )


def report_update_result[T: Expirable](
    result: UpdateResult[T],
    *,
    messenger: Console,
    dataset_name: str,
) -> T:
    """Report an update result and return the current response state."""
    if result.status is UpdateStatus.FAILED:
        messenger.print(
            f"Failed to fetch {dataset_name}: "
            f"{result.failure_message or 'Update failed.'}"
        )
        raise typer.Exit(code=1)

    if result.status is UpdateStatus.SKIPPED:
        messenger.print(f"Using cached {dataset_name}...")
        response = result.previous_state
        messenger.print(f"\tThe stored dataset for {dataset_name} is already current.")
    else:
        response = result.new_state
    if response is None:
        messenger.print(f"No {dataset_name} response is available after update.")
        raise typer.Exit(code=1)

    expiration = response.argus_expires_at or response.expires_at
    if expiration is None:
        messenger.print("\tDataset expiration is unavailable.")
    else:
        seconds_until_expiration = (
            Instant.parse_iso(expiration) - Instant.now()
        ).total("seconds")
        if seconds_until_expiration >= 0:
            messenger.print(
                f"\tDataset expires in {ceil(seconds_until_expiration)} seconds."
            )
        else:
            messenger.print(
                f"\tDataset expired {ceil(-seconds_until_expiration)} seconds ago."
            )
    if result.status is not UpdateStatus.SKIPPED:
        messenger.print(f"\tFetched and stored {dataset_name}.")
    return response


def resolve_corporation_arguments(
    *,
    settings: EveArgusSettings,
    corporation_id: int | None,
    character_id: int | None,
    credential_name: str | None,
) -> tuple[int, int, str]:
    """Resolve corporation command arguments from explicit values or defaults."""
    resolved_corporation_id = (
        settings.corporation_id if corporation_id is None else corporation_id
    )
    if resolved_corporation_id is None:
        raise typer.BadParameter(
            "Provide --corporation-id or configure default_ids.corporation_id."
        )

    resolved_character_id = (
        settings.character_id if character_id is None else character_id
    )
    if resolved_character_id is None:
        raise typer.BadParameter(
            "Provide --character-id or configure default_ids.character_id."
        )

    resolved_credential_name = (
        settings.credential_name if credential_name is None else credential_name
    )
    if not resolved_credential_name or not resolved_credential_name.strip():
        raise typer.BadParameter(
            "Provide --credential-name or configure default_ids.credential_name."
        )
    return resolved_corporation_id, resolved_character_id, resolved_credential_name
