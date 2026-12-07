"""Export static types as a CSV file without refreshing the database."""

import csv
import logging
import sqlite3
from io import StringIO
from pathlib import Path
from typing import Annotated

import msgspec
import typer
from pfmsoft.eve_sd.errors import SdeError
from rich.console import Console

from pfmsoft.eve_argus.cli.export._helpers import (
    check_destination,
    check_output_paths,
    write_outputs,
)
from pfmsoft.eve_argus.cli.helpers import get_eve_argus_settings_from_context
from pfmsoft.eve_argus.esd.eve_sde_msgspec import converters
from pfmsoft.eve_argus.esd.eve_sde_msgspec.models import (
    CategoriesRecord,
    GroupsRecord,
    Localized,
    MetaGroupsRecord,
    TypesRecord,
)
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static.derived_market_groups import DerivedMarketGroup
from pfmsoft.eve_argus.static.snapshot import open_snapshot

logger = logging.getLogger(__name__)
app = typer.Typer(no_args_is_help=True)


@app.command(name="types")
def types(
    ctx: typer.Context,
    to: Annotated[
        Path, typer.Option("--to", help="Directory for the types CSV export.")
    ],
    include_unpublished: Annotated[
        bool,
        typer.Option(
            "--include-unpublished", help="Include unpublished types in the export."
        ),
    ] = False,
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="Replace an existing export file.")
    ] = False,
    quiet: Annotated[
        bool, typer.Option("--quiet", help="Suppress success messages, not errors.")
    ] = False,
) -> None:
    """Export types from the configured Argus static database, offline."""
    settings = get_eve_argus_settings_from_context(ctx)
    try:
        _export_types(
            settings=settings,
            destination=to,
            include_unpublished=include_unpublished,
            overwrite=overwrite,
            messenger=Console(stderr=True, quiet=quiet),
        )
    except (OSError, sqlite3.Error, SdeError, ValueError) as error:
        logger.error("Types export failed: %s", error)
        Console(stderr=True).print(f"Error: {error}", markup=False)
        raise typer.Exit(code=1) from error


def _export_types(
    *,
    settings: EveArgusSettings,
    destination: Path,
    include_unpublished: bool,
    overwrite: bool,
    messenger: Console,
) -> None:
    """Render all type rows before writing the CSV file."""
    check_destination(destination)
    with open_snapshot(settings) as snapshot:
        release_id = snapshot.release_id
        dataset = {
            record.typeID: record
            for _, record in snapshot.records(
                "types",
                converter=converters.types,
                published=None if include_unpublished else True,
            )
        }
        groups = {
            record.groupID: record
            for _, record in snapshot.records("groups", converter=converters.groups)
        }
        categories = {
            record.categoryID: record
            for _, record in snapshot.records(
                "categories", converter=converters.categories
            )
        }
        market_groups = snapshot.market_groups()
        meta_groups = {
            record.metaGroupID: record
            for _, record in snapshot.records(
                "metaGroups", converter=converters.metaGroups
            )
        }

    output_path = destination / f"types-release-{release_id}.csv"
    check_output_paths(paths=[output_path], overwrite=overwrite)
    csv_stream = StringIO(newline="")
    writer = csv.DictWriter(csv_stream, fieldnames=_fieldnames(), lineterminator="\n")
    writer.writeheader()
    for type_id in sorted(dataset):
        writer.writerow(
            _build_row(
                record=dataset[type_id],
                release_id=release_id,
                groups=groups,
                categories=categories,
                market_groups=market_groups,
                meta_groups=meta_groups,
            )
        )
    write_outputs(
        contents={output_path: csv_stream.getvalue()},
        overwrite=overwrite,
        messenger=messenger,
    )


def _fieldnames() -> list[str]:
    """Return type CSV columns, with linked names and description at the end."""
    result: list[str] = ["typeID"]
    for field in msgspec.structs.fields(TypesRecord):
        if field.name in {"description", "typeID"}:
            continue
        result.append(field.name)
        match field.name:
            case "groupID":
                result.extend(("group_name", "categoryID", "category_name"))
            case "marketGroupID":
                result.append("market_group_name")
            case "metaGroupID":
                result.append("meta_group_name")
            case _:
                pass
    result.extend(("market_group_path", "description"))
    return result


def _build_row(
    *,
    record: TypesRecord,
    release_id: str,
    groups: dict[int, GroupsRecord],
    categories: dict[int, CategoriesRecord],
    market_groups: dict[int, DerivedMarketGroup],
    meta_groups: dict[int, MetaGroupsRecord],
) -> dict[str, object]:
    """Add names for a type's referenced group, category, and market metadata."""
    group = groups.get(record.groupID)
    if group is None:
        raise ValueError(
            f"types in release {release_id}: type {record.typeID} refers to "
            f"missing group {record.groupID}"
        )
    category = categories.get(group.categoryID)
    if category is None:
        raise ValueError(
            f"groups in release {release_id}: group {group.groupID} refers to "
            f"missing category {group.categoryID}"
        )
    market_group = (
        market_groups.get(record.marketGroupID)
        if isinstance(record.marketGroupID, int)
        else None
    )
    meta_group = (
        meta_groups.get(record.metaGroupID)
        if isinstance(record.metaGroupID, int)
        else None
    )
    if isinstance(record.marketGroupID, int) and market_group is None:
        raise ValueError(
            f"types in release {release_id}: type {record.typeID} refers to "
            f"missing market group {record.marketGroupID}"
        )
    if isinstance(record.metaGroupID, int) and meta_group is None:
        raise ValueError(
            f"types in release {release_id}: type {record.typeID} refers to "
            f"missing meta group {record.metaGroupID}"
        )
    if market_group is not None and not market_group.path_names:
        raise ValueError(
            f"Derived market group {record.marketGroupID} for release {release_id} "
            "has an empty path"
        )
    values: dict[str, object] = {
        field.name: getattr(record, field.name)
        for field in msgspec.structs.fields(TypesRecord)
    }
    for key, value in values.items():
        if isinstance(value, msgspec.UnsetType):
            values[key] = None
        elif isinstance(value, Localized):
            values[key] = value.en
    return {
        **values,
        "group_name": group.name.en,
        "categoryID": group.categoryID,
        "category_name": category.name.en,
        "market_group_name": market_group.path_names[-1] if market_group else "",
        "meta_group_name": meta_group.name.en if meta_group is not None else "",
        "market_group_path": (
            "/".join(market_group.path_names) if market_group is not None else ""
        ),
    }
