"""Export the configured static market-group dataset without refreshing it."""

import csv
import json
import logging
import sqlite3
from dataclasses import asdict, dataclass, fields
from io import StringIO
from pathlib import Path
from typing import Annotated

import typer
from pfmsoft.eve_sd.errors import SdeError
from rich.console import Console

from pfmsoft.eve_argus.cli.export._helpers import (
    check_destination,
    check_output_paths,
    write_outputs,
)
from pfmsoft.eve_argus.cli.helpers import (
    LegacyStaticOption,
    get_eve_argus_settings_from_context,
    validate_static_source_options,
)
from pfmsoft.eve_argus.models.types import Language
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static import open_static_snapshot

logger = logging.getLogger(__name__)
app = typer.Typer(no_args_is_help=True)


@dataclass(frozen=True, slots=True, kw_only=True)
class _ExportMarketGroup:
    market_group_id: int
    description: str
    has_types: bool
    icon_id: int | None
    int_path: tuple[int, ...]
    name: str
    parent_group_id: int | None
    str_path: tuple[str, ...]
    types: tuple[int, ...]


@app.command(name="market-groups")
def market_groups(
    ctx: typer.Context,
    to: Annotated[
        Path, typer.Option("--to", help="Directory for market-group JSON and CSV.")
    ],
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="Replace existing export files.")
    ] = False,
    quiet: Annotated[
        bool, typer.Option("--quiet", help="Suppress success messages, not errors.")
    ] = False,
    argus_static: Annotated[
        bool,
        typer.Option(
            "--argus-static",
            help="Read the active Argus-owned generation; never fall back to Eve-SD.",
        ),
    ] = False,
    legacy_static: LegacyStaticOption = False,
    language: Annotated[
        Language | None,
        typer.Option(
            "--language",
            help="Language for --argus-static; defaults to the captured application setting.",
        ),
    ] = None,
) -> None:
    """Export all market groups from the configured Argus static database, offline."""
    validate_static_source_options(
        argus_static=argus_static, legacy_static=legacy_static
    )
    settings = get_eve_argus_settings_from_context(ctx)
    try:
        _export_market_groups(
            settings=settings,
            destination=to,
            overwrite=overwrite,
            messenger=Console(stderr=True, quiet=quiet),
            argus_static=argus_static,
            language=language,
        )
    except (
        OSError,
        sqlite3.Error,
        SdeError,
        ValueError,
        LookupError,
        RuntimeError,
    ) as error:
        logger.error("Market-group export failed: %s", error)
        Console(stderr=True).print(f"Error: {error}", markup=False)
        raise typer.Exit(code=1) from error


def _export_market_groups(
    *,
    settings: EveArgusSettings,
    destination: Path,
    overwrite: bool,
    messenger: Console,
    argus_static: bool = False,
    language: Language | None = None,
) -> None:
    """Read and render the whole dataset before writing either output file."""
    check_destination(destination)
    if argus_static:
        with open_static_snapshot(settings) as argus_snapshot:
            release_id = argus_snapshot.release_id
            dataset: dict[int, _ExportMarketGroup] = {}
            groups = argus_snapshot.market_groups(language=language)
            paths = (
                argus_snapshot.market_group_paths(group_ids=groups, language=language)
                if groups
                else {}
            )
            memberships = argus_snapshot.market_group_memberships(language=language)
            for group_id, record in groups.items():
                path_ids, path_names = paths[group_id]
                dataset[group_id] = _ExportMarketGroup(
                    market_group_id=group_id,
                    description=(
                        "NOT_DEFINED"
                        if record.description is None
                        else record.description
                    ),
                    has_types=record.has_types,
                    icon_id=record.icon_id,
                    int_path=path_ids,
                    name=record.name,
                    parent_group_id=record.parent_group_id,
                    str_path=path_names,
                    types=memberships[group_id],
                )
    else:
        if language is not None:
            raise ValueError("--language requires --argus-static")
        release_id, dataset = _load_legacy_market_groups(settings)
    paths = [
        destination / f"market-groups-release-{release_id}.{suffix}"
        for suffix in ("json", "csv")
    ]
    check_output_paths(paths=paths, overwrite=overwrite)
    records = {key: asdict(dataset[key]) for key in sorted(dataset)}
    json_content = json.dumps(records, indent=2, ensure_ascii=False) + "\n"
    csv_stream = StringIO(newline="")
    writer = csv.DictWriter(
        csv_stream,
        fieldnames=[field.name for field in fields(_ExportMarketGroup)],
        lineterminator="\n",
    )
    writer.writeheader()
    for market_group_id in sorted(
        records, key=lambda group_id: "/".join(dataset[group_id].str_path)
    ):
        record = records[market_group_id]
        writer.writerow(
            {
                **{
                    key: json.dumps(value, ensure_ascii=False)
                    if isinstance(value, (tuple, list, dict))
                    else value
                    for key, value in record.items()
                },
                "str_path": "/".join(dataset[market_group_id].str_path),
            }
        )
    write_outputs(
        contents=dict(zip(paths, (json_content, csv_stream.getvalue()), strict=True)),
        overwrite=overwrite,
        messenger=messenger,
    )


def _load_legacy_market_groups(
    settings: EveArgusSettings,
) -> tuple[str, dict[int, _ExportMarketGroup]]:
    from pfmsoft.eve_argus.eve_sde_msgspec import converters
    from pfmsoft.eve_argus.eve_sde_msgspec.models import Localized
    from pfmsoft.eve_argus.static.snapshot import open_snapshot

    with open_snapshot(settings) as snapshot:
        release_id = snapshot.release_id
        derived = snapshot.market_groups()
        groups = snapshot.records("marketGroups", converter=converters.marketGroups)
        if {record.marketGroupID for _, record in groups} != derived.keys():
            raise ValueError(
                f"Derived market groups do not match release {release_id}. "
                "Fix the derived data or roll back to a compatible retained release."
            )
        dataset = {
            record.marketGroupID: _ExportMarketGroup(
                market_group_id=record.marketGroupID,
                description=(
                    record.description.en
                    if isinstance(record.description, Localized)
                    else "NOT_DEFINED"
                ),
                has_types=record.hasTypes,
                icon_id=record.iconID if isinstance(record.iconID, int) else None,
                int_path=derived[record.marketGroupID].path_ids,
                name=record.name.en,
                parent_group_id=(
                    record.parentGroupID
                    if isinstance(record.parentGroupID, int)
                    else None
                ),
                str_path=derived[record.marketGroupID].path_names,
                types=derived[record.marketGroupID].type_ids,
            )
            for _, record in groups
        }
        return release_id, dataset
