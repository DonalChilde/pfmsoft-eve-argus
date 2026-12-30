"""Export static types as a CSV file without refreshing the database."""

import csv
import logging
import sqlite3
from dataclasses import asdict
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
    use_argus_static,
)
from pfmsoft.eve_argus.models.types import Language
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static import (
    ArgusSnapshot,
    CategoryRecord,
    GroupRecord,
    MetaGroupRecord,
    TypeRecord,
    open_static_snapshot,
)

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
            help="Argus language; defaults to the captured application setting.",
        ),
    ] = None,
) -> None:
    """Export types from the configured Argus static database, offline."""
    argus_static = use_argus_static(
        argus_static=argus_static, legacy_static=legacy_static
    )
    settings = get_eve_argus_settings_from_context(ctx)
    try:
        _export_types(
            settings=settings,
            destination=to,
            include_unpublished=include_unpublished,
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
    argus_static: bool = True,
    language: Language | None = None,
) -> None:
    """Render all type rows before writing the CSV file."""
    check_destination(destination)
    if argus_static:
        with open_static_snapshot(settings) as snapshot:
            release_id = snapshot.release_id
            rows = _argus_rows(
                snapshot, include_unpublished=include_unpublished, language=language
            )
    else:
        if language is not None:
            raise ValueError("--language is not supported with --legacy-static")
        from pfmsoft.eve_argus.cli.export._legacy_types import legacy_rows

        release_id, rows = legacy_rows(
            settings, include_unpublished=include_unpublished
        )

    output_path = destination / f"types-release-{release_id}.csv"
    check_output_paths(paths=[output_path], overwrite=overwrite)
    csv_stream = StringIO(newline="")
    writer = csv.DictWriter(csv_stream, fieldnames=_fieldnames(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    write_outputs(
        contents={output_path: csv_stream.getvalue()},
        overwrite=overwrite,
        messenger=messenger,
    )


_ARGUS_FIELDS = {
    "typeID": "type_id",
    "basePrice": "base_price",
    "capacity": "capacity",
    "description": "description",
    "factionID": "faction_id",
    "graphicID": "graphic_id",
    "groupID": "group_id",
    "iconID": "icon_id",
    "isDynamicType": "is_dynamic_type",
    "isRepackable": "is_repackable",
    "marketGroupID": "market_group_id",
    "mass": "mass",
    "metaGroupID": "meta_group_id",
    "metaLevel": "meta_level",
    "name": "name",
    "packagedVolume": "packaged_volume",
    "portionSize": "portion_size",
    "published": "published",
    "raceID": "race_id",
    "radius": "radius",
    "shipTreeGroupID": "ship_tree_group_id",
    "soundID": "sound_id",
    "techLevel": "tech_level",
    "variationParentTypeID": "variation_parent_type_id",
    "volume": "volume",
}


def _argus_rows(
    snapshot: ArgusSnapshot, *, include_unpublished: bool, language: Language | None
) -> list[dict[str, object]]:
    types = snapshot.types(
        published=None if include_unpublished else True, language=language
    )
    groups = snapshot.groups(published=None, language=language)
    categories = snapshot.categories(published=None, language=language)
    meta_groups = snapshot.meta_groups(language=language)
    market_groups = snapshot.market_groups(language=language)
    group_ids = {
        record.market_group_id
        for record in types.values()
        if record.market_group_id is not None
        and record.market_group_id in market_groups
    }
    paths = (
        {
            group_id: path_names
            for group_id, (_, path_names) in snapshot.market_group_paths(
                group_ids=group_ids, language=language
            ).items()
        }
        if group_ids
        else {}
    )
    return [
        _build_argus_row(
            record=record,
            release_id=snapshot.release_id,
            groups=groups,
            categories=categories,
            meta_groups=meta_groups,
            paths=paths,
        )
        for record in types.values()
    ]


def _build_argus_row(
    *,
    record: TypeRecord,
    release_id: str,
    groups: dict[int, GroupRecord],
    categories: dict[int, CategoryRecord],
    meta_groups: dict[int, MetaGroupRecord],
    paths: dict[int, tuple[str, ...]],
) -> dict[str, object]:
    group = groups.get(record.group_id)
    if group is None:
        raise ValueError(
            f"types in release {release_id}: type {record.type_id} refers to "
            f"missing group {record.group_id}"
        )
    category = categories.get(group.category_id)
    if category is None:
        raise ValueError(
            f"groups in release {release_id}: group {group.group_id} refers to "
            f"missing category {group.category_id}"
        )
    path = (
        paths.get(record.market_group_id)
        if record.market_group_id is not None
        else None
    )
    if record.market_group_id is not None and not path:
        raise ValueError(
            f"types in release {release_id}: type {record.type_id} refers to "
            f"missing market group or path {record.market_group_id}"
        )
    meta = (
        meta_groups.get(record.meta_group_id)
        if record.meta_group_id is not None
        else None
    )
    if record.meta_group_id is not None and meta is None:
        raise ValueError(
            f"types in release {release_id}: type {record.type_id} refers to "
            f"missing meta group {record.meta_group_id}"
        )
    values = asdict(record)
    return {
        **{source: values[field] for source, field in _ARGUS_FIELDS.items()},
        "group_name": group.name,
        "categoryID": group.category_id,
        "category_name": category.name,
        "market_group_name": path[-1] if path else "",
        "meta_group_name": meta.name if meta is not None else "",
        "market_group_path": "/".join(path) if path else "",
    }


def _fieldnames() -> list[str]:
    """Return type CSV columns, with linked names and description at the end."""
    result: list[str] = ["typeID"]
    for field in _ARGUS_FIELDS:
        if field in {"description", "typeID"}:
            continue
        result.append(field)
        match field:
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
