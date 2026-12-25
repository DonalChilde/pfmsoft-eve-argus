"""Read-only Argus snapshot inputs for industry reports."""

import sqlite3
from contextlib import ExitStack
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from typing import Literal

import msgspec

from pfmsoft.eve_argus.dynamic import read as dynamic_read
from pfmsoft.eve_argus.dynamic.models import ResponseMetadata
from pfmsoft.eve_argus.eve_sde_msgspec import converters
from pfmsoft.eve_argus.eve_sde_msgspec.models import (
    BlueprintsRecord,
    TypesRecord,
    blueprints_InventionActivity,
    blueprints_ProductionActivity,
)
from pfmsoft.eve_argus.helpers.connection_helpers import db_connection_manager
from pfmsoft.eve_argus.market_history import read as history_read
from pfmsoft.eve_argus.market_history.history_summary import (
    calculate_history_summary,
    date_range_days,
)
from pfmsoft.eve_argus.models.market_hubs import MARKET_HUBS
from pfmsoft.eve_argus.pi.catalog import load_catalog
from pfmsoft.eve_argus.pi.models import Tier
from pfmsoft.eve_argus.reports.corp_blueprints import classify_blueprint_quantity
from pfmsoft.eve_argus.reports.industry import (
    Blueprint,
    Inputs,
    Invention,
    Item,
    Market,
    Material,
    Original,
    Planner,
    Source,
    Unavailable,
)
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static import open_static_snapshot
from pfmsoft.eve_argus.static.derived_market_groups import (
    argus_market_paths,
    resolve_market_path,
)
from pfmsoft.eve_argus.static.models import (
    BlueprintActivityRecord,
    BlueprintMaterialRecord,
    BlueprintProductRecord,
    BlueprintRecord,
    BlueprintSkillRecord,
    CategoryRecord,
    GroupRecord,
    TypeRecord,
)
from pfmsoft.eve_argus.static.snapshot import open_snapshot

D = Decimal


def _optional[T](value: T | msgspec.UnsetType) -> T | None:
    return None if value is msgspec.UNSET else value


def _legacy_type(record: TypesRecord) -> TypeRecord:
    return TypeRecord(
        type_id=record.typeID,
        group_id=record.groupID,
        name=record.name.en,
        market_group_id=_optional(record.marketGroupID),
        meta_group_id=_optional(record.metaGroupID),
        meta_level=_optional(record.metaLevel),
        packaged_volume=_optional(record.packagedVolume),
        portion_size=_optional(record.portionSize),
        published=_optional(record.published),
        tech_level=_optional(record.techLevel),
        volume=_optional(record.volume),
    )


def _legacy_blueprint(record: BlueprintsRecord) -> BlueprintRecord:
    activities: dict[str, BlueprintActivityRecord] = {}
    for kind in (
        "copying",
        "invention",
        "manufacturing",
        "reaction",
        "research_material",
        "research_time",
    ):
        activity = getattr(record.activities, kind)
        if activity is msgspec.UNSET:
            continue
        materials = (
            tuple(
                BlueprintMaterialRecord(type_id=m.typeID, quantity=m.quantity)
                for m in activity.materials
            )
            if activity.materials is not msgspec.UNSET
            else None
        )
        skills = (
            tuple(
                BlueprintSkillRecord(type_id=s.typeID, level=s.level)
                for s in activity.skills
            )
            if activity.skills is not msgspec.UNSET
            else None
        )
        products: tuple[BlueprintProductRecord, ...] | None = None
        if isinstance(
            activity, (blueprints_InventionActivity, blueprints_ProductionActivity)
        ):
            if activity.products is not msgspec.UNSET:
                products = tuple(
                    BlueprintProductRecord(
                        type_id=p.typeID,
                        quantity=p.quantity,
                        probability=_optional(p.probability)
                        if isinstance(activity, blueprints_InventionActivity)
                        else None,
                    )
                    for p in activity.products
                )
        activities[kind] = BlueprintActivityRecord(
            time=activity.time, materials=materials, products=products, skills=skills
        )
    return BlueprintRecord(
        blueprint_type_id=record.blueprintTypeID,
        max_production_limit=record.maxProductionLimit,
        activities=activities,
    )


def source(metadata: ResponseMetadata, *, label: str) -> Source:
    """Preserve response-ID linkage and Argus-expiry precedence."""
    return Source(
        label=label,
        reference=str(metadata.response_metadata_id),
        received_at=metadata.received_at,
        expires_at=metadata.expires_at,
        argus_expires_at=metadata.argus_expires_at,
    )


def history_market(
    connection: sqlite3.Connection,
    *,
    region_id: int,
    station_id: int,
    type_id: int,
    sources: list[Source],
    before: str,
    history_stale_days: int = 7,
) -> Market:
    """Anchor ten calendar days to this region/type's latest completed record."""
    if history_stale_days < 0:
        raise ValueError("History stale days must be nonnegative.")
    row = connection.execute(
        "SELECT MAX(date_) FROM market_history "
        "WHERE region_id = ? AND type_id = ? AND date_ < ?",
        (region_id, type_id, before),
    ).fetchone()
    newest = row[0] if row else None
    if newest is None:
        return Market(station_id=station_id, type_id=type_id)
    dates = date_range_days(newest, 10)
    records = history_read.market_history_date_range(
        connection,
        region_id=region_id,
        type_id=type_id,
        start=max(dates),
        end=min(dates),
    )
    summary = calculate_history_summary(records, dates)
    for received, expires, argus in sorted(
        {(r.received_at, r.expires_at, r.argus_expires_at) for r in records},
        key=lambda metadata: metadata[0],
    ):
        sources.append(
            Source(
                label=f"History region {region_id}, type {type_id}",
                reference=f"{min(dates)}..{max(dates)}; receipt {received}",
                received_at=received,
                expires_at=expires,
                argus_expires_at=argus,
                history_stale_days=history_stale_days,
            )
        )
    return Market(
        station_id=station_id,
        type_id=type_id,
        history_price=summary.average if sum(r.volume for r in records) > 0 else None,
        daily_sales=summary.volume,
        history_start=min(dates),
        history_end=max(dates),
        days_present=10 - summary.missing,
    )


def select_sample(data: Inputs) -> tuple[int, ...]:
    """Select bounded representative owned routes, flagging absent coverage."""
    planner = Planner(data)
    eligible: dict[str, list[int]] = {
        "ordinary": [],
        "t2": [],
        "t2-ship-rig": [],
        "chain": [],
    }
    for type_id in sorted(planner.routes):
        item = data.items[type_id]
        if item.family == "unsupported" or type_id in data.reaction_products:
            continue
        try:
            planner.blueprint_access(planner.route(type_id))
        except Unavailable:
            continue
        eligible[item.family].append(type_id)
        try:
            graph = planner.graph(type_id, "make-all-inputs")
        except Unavailable:
            continue
        if len(graph) > 1:
            eligible["chain"].append(type_id)
    selected: set[int] = set()
    for family, ids in eligible.items():
        if ids:
            selected.add(ids[0])
        else:
            data.warnings.append(
                f"No eligible representative for sample category: {family}."
            )
    if not selected:
        raise ValueError("No supported owned-BPO manufacturing/invention routes found.")
    return tuple(sorted(selected))


def select_bpo_products(
    data: Inputs,
    *,
    published_blueprint_ids: set[int],
    owned: bool,
    marketable_source_ids: set[int] | None = None,
    me: int = 10,
    te: int = 20,
) -> tuple[int, ...]:
    """Select published source BPO products and every supported invention result.

    Not-owned selection adds explicitly hypothetical access to missing published
    BPOs, including component sources, without changing actual owned research.
    Manufactured outputs must have meta level 0 or 5 in not-owned selection,
    including invention results and hypothetical component BPOs.
    """
    if not 0 <= me <= 10 or not 0 <= te <= 20:
        raise ValueError("Unowned BPO ME must be 0-10 and TE must be 0-20.")
    owned_ids = {o.blueprint_id for o in data.originals}
    invented_ids = {route.target_blueprint_id for route in data.inventions}
    sources = {
        bp.blueprint_id: bp
        for bp in data.blueprints.values()
        if bp.blueprint_id in published_blueprint_ids
        and (
            owned
            or marketable_source_ids is None
            or bp.blueprint_id in marketable_source_ids
        )
        and bp.blueprint_id not in invented_ids
        and bp.copying_seconds is not None
        and data.items[bp.product_id].family == "ordinary"
        and (owned or data.items[bp.product_id].meta_level in (0, 5))
        and bp.product_id not in data.reaction_products
    }
    if not owned:
        for bp_id, bp in tuple(sources.items()):
            if bp.copying_seconds is not None and bp.copying_seconds <= 0:
                item = data.items.get(bp_id)
                name = item.name if item is not None else "UNKNOWN"
                data.warnings.append(
                    f"Excluded hypothetical BPO {name} ({bp_id}): "
                    f"invalid copying duration {bp.copying_seconds}; "
                    "a copying activity with positive duration is required."
                )
                del sources[bp_id]
    selected_sources = {bp_id for bp_id in sources if (bp_id in owned_ids) == owned}
    products = {sources[bp_id].product_id for bp_id in selected_sources}
    for route in data.inventions:
        target = data.blueprints.get(route.target_blueprint_id)
        if (
            route.source_blueprint_id in selected_sources
            and target is not None
            and target.blueprint_id in published_blueprint_ids
            and data.items[target.product_id].family in ("t2", "t2-ship-rig")
            and (owned or data.items[target.product_id].meta_level in (0, 5))
            and target.product_id not in data.reaction_products
        ):
            products.add(target.product_id)
    if not products:
        raise ValueError(
            f"No supported published {'owned' if owned else 'not-owned'} BPOs found."
        )
    if not owned:
        hypothetical = tuple(
            Original(blueprint_id=bp_id, item_id=None, me=me, te=te)
            for bp_id in sorted(sources.keys() - owned_ids)
        )
        data.originals += hypothetical
        data.warnings.append(
            f"Not-owned selection: hypothetical access to {len(hypothetical)} "
            f"unowned published BPO types at ME{me}/TE{te}, including component "
            "BPOs. Actual owned ME/TE is preserved. BPO acquisition and research "
            "costs/time are excluded; invented BPCs remain ME2/TE4."
        )
    return tuple(sorted(products))


def read_inputs(
    settings: EveArgusSettings,
    *,
    corporation_id: int,
    system_id: int,
    generated_at: datetime,
    product_ids: tuple[int, ...] = (),
    selection: Literal["sample", "owned", "not-owned"] = "sample",
    me: int = 10,
    te: int = 20,
    history_stale_days: int = 7,
    build_pi: bool = False,
    argus_static: bool = False,
) -> tuple[Inputs, tuple[int, ...]]:
    """Read selected snapshots without fetching, migration, or schema initialization.

    The Argus path uses read-only dynamic data and does not fall back to Eve-SD.
    """
    if corporation_id < 1:
        raise ValueError("Corporation ID must be positive.")
    if system_id < 1:
        raise ValueError("Solar system ID must be positive.")
    if history_stale_days < 0:
        raise ValueError("History stale days must be nonnegative.")
    if selection not in ("sample", "owned", "not-owned"):
        raise ValueError("Unknown blueprint selection.")
    if product_ids and selection != "sample":
        raise ValueError("Product IDs cannot be combined with a BPO selection.")
    if any(t < 1 for t in product_ids):
        raise ValueError("Product IDs must be positive.")
    if not 0 <= me <= 10 or not 0 <= te <= 20:
        raise ValueError("Unowned BPO ME must be 0-10 and TE must be 0-20.")
    with ExitStack() as stack:
        if argus_static:
            dynamic = stack.enter_context(
                db_connection_manager(settings.argus_dynamic_database, read_only=True)
            )
            argus = stack.enter_context(open_static_snapshot(settings))
            legacy = None
            release_id = argus.release_id
        else:
            legacy = stack.enter_context(open_snapshot(settings))
            argus = None
            dynamic = legacy.dynamic_connection
            release_id = legacy.release_id
        history_path = settings.market_history_database
        history = None
        if history_path.exists() and not history_path.is_file():
            raise ValueError(f"Market history database is not a file: {history_path}")
        if history_path.is_file():
            history = sqlite3.connect(
                history_path.resolve().as_uri() + "?mode=ro", uri=True
            )
            stack.callback(history.close)
            history.execute("PRAGMA query_only = ON")
        if argus is not None:
            types = argus.types()
            groups = argus.groups()
            categories = argus.categories()
            market_groups = argus_market_paths(argus)
            english_types = argus.types(language="en")
            english_groups = argus.groups(language="en")
            english_market_groups = {
                group_id: replace(
                    group,
                    path_names=argus.market_group_path(group_id, language="en")[1],
                )
                for group_id, group in market_groups.items()
            }
            raw_bps = list(argus.blueprints().items())
            systems = {
                key: record.name for key, record in argus.solar_systems().items()
            }
        else:
            assert legacy is not None
            types: dict[int, TypeRecord] = {}
            for key, record in legacy.records("types", converter=converters.types):
                if key != record.typeID:
                    raise ValueError(f"Inconsistent static type key {key}.")
                types[record.typeID] = _legacy_type(record)
            groups: dict[int, GroupRecord] = {}
            for key, record in legacy.records("groups", converter=converters.groups):
                if key != record.groupID:
                    raise ValueError(f"Inconsistent static group key {key}.")
                groups[record.groupID] = GroupRecord(
                    group_id=record.groupID,
                    category_id=record.categoryID,
                    name=record.name.en,
                )
            categories: dict[int, CategoryRecord] = {}
            for key, record in legacy.records(
                "categories", converter=converters.categories
            ):
                if key != record.categoryID:
                    raise ValueError(f"Inconsistent static category key {key}.")
                categories[record.categoryID] = CategoryRecord(
                    category_id=record.categoryID,
                    name=record.name.en,
                    published=record.published,
                )
            market_groups = legacy.market_groups()
            english_types = types
            english_groups = groups
            english_market_groups = market_groups
            raw_bps = legacy.records("blueprints", converter=lambda record: record)
            systems: dict[int, str] = {}
            for key, record in legacy.records(
                "mapSolarSystems", converter=converters.mapSolarSystems
            ):
                if key != record.solarSystemID:
                    raise ValueError(f"Inconsistent static solar system key {key}.")
                systems[record.solarSystemID] = record.name.en
        system_name = systems.get(system_id)
        if system_name is None:
            raise ValueError(f"Unknown solar system ID {system_id} in static data.")
        price_responses = dynamic_read.markets_prices_responses(dynamic)
        index_responses = dynamic_read.system_cost_indices_responses(dynamic)
        blueprint_responses = dynamic_read.corporation_blueprints_responses(
            dynamic, corporation_id
        )
        for label, responses, hint in (
            ("adjusted prices", price_responses, "markets-prices"),
            ("industry indices", index_responses, "industry-systems"),
            (
                "corporation BPO inventory",
                blueprint_responses,
                "corporation-blueprints",
            ),
        ):
            if not responses:
                raise ValueError(f"Missing {label}; run eve-argus fetch {hint}.")
        prices = dynamic_read.markets_prices(
            dynamic, price_responses[0].response_metadata_id
        )
        indices = dynamic_read.system_cost_indices(
            dynamic, index_responses[0].response_metadata_id
        )
        owned = dynamic_read.corporation_blueprints(
            dynamic, blueprint_responses[0].response_metadata_id
        )
        system_indices = indices.records.get(system_id)
        if system_indices is None:
            raise ValueError(
                f"Indices for {system_name} ({system_id}) absent; "
                "run eve-argus fetch industry-systems."
            )
        for record in owned.records.values():
            classify_blueprint_quantity(record.quantity)
        items: dict[int, Item] = {}
        for t in types.values():
            group = groups.get(t.group_id)
            if group is None:
                raise ValueError(
                    f"Type {t.type_id} references missing group {t.group_id}."
                )
            if (
                t.published is not True
                and isinstance(t.market_group_id, int)
                and t.market_group_id not in market_groups
            ):
                path = None
                english_path = None
            else:
                _, _, _, path = resolve_market_path(
                    type_id=t.type_id, types=types, market_groups=market_groups
                )
                _, _, _, english_path = resolve_market_path(
                    type_id=t.type_id, types=types, market_groups=english_market_groups
                )
            is_rig = english_path is not None and any(
                p.casefold() == "rigs" or p.casefold().endswith(" rigs")
                for p in english_path
            )
            family = "ordinary"
            if t.tech_level == 3 or t.meta_group_id == 14:
                family = "unsupported"
            elif t.tech_level == 2 or t.meta_group_id == 2:
                family = "t2-ship-rig" if group.category_id == 6 or is_rig else "t2"
            volume = t.packaged_volume if t.packaged_volume is not None else t.volume
            items[t.type_id] = Item(
                type_id=t.type_id,
                name=t.name,
                portion_size=t.portion_size,
                family=family,
                meta_level=t.meta_level,
                market_path="/".join(path) if path is not None else None,
                volume=None if volume is None else D(str(volume)),
                group_id=t.group_id,
                category_id=group.category_id,
                category_name=(
                    categories[group.category_id].name
                    if group.category_id in categories
                    else f"UNKNOWN {group.category_id}"
                ),
                group_name=group.name,
            )
        bps: dict[int, Blueprint] = {}
        inventions: list[Invention] = []
        reactions: set[int] = set()
        for key, record in raw_bps:
            blueprint_type = types.get(key) if isinstance(key, int) else None
            if blueprint_type is None:
                raise ValueError(f"Static blueprint {key} has no matching type.")
            if blueprint_type.published is not True:
                continue
            if isinstance(record, BlueprintRecord):
                raw = record
            else:
                try:
                    raw = _legacy_blueprint(converters.blueprints(record))
                except msgspec.ValidationError as error:
                    raise ValueError(
                        f"Cannot validate blueprints for release {release_id}: "
                        f"{error}. Update Argus or roll back to a compatible retained release."
                    ) from error
            if key != raw.blueprint_type_id:
                raise ValueError(f"Inconsistent static blueprint key {key}.")
            manufacturing = raw.activities.get("manufacturing")
            if manufacturing is not None:
                products = manufacturing.products or ()
                if len(products) != 1:
                    continue
                if (
                    raw.blueprint_type_id not in types
                    or products[0].type_id not in types
                ):
                    raise ValueError(
                        f"Blueprint {raw.blueprint_type_id} references a missing "
                        f"static blueprint or product type {products[0].type_id}."
                    )
                science_skills = 0
                skills = manufacturing.skills or ()
                for skill in skills:
                    skill_type = english_types.get(skill.type_id)
                    if skill_type is None:
                        raise ValueError(
                            f"Missing static skill type {skill.type_id} for blueprint "
                            f"{raw.blueprint_type_id}; repair or roll back static data."
                        )
                    skill_group = english_groups.get(skill_type.group_id)
                    if skill_group is None:
                        raise ValueError(
                            f"Missing static group {skill_type.group_id} for skill "
                            f"{skill.type_id}; repair or roll back static data."
                        )
                    science_skills += (
                        skill_group.name == "Science" and skill_type.name != "Science"
                    )
                copying = raw.activities.get("copying")
                bps[raw.blueprint_type_id] = Blueprint(
                    blueprint_id=raw.blueprint_type_id,
                    product_id=products[0].type_id,
                    output=products[0].quantity,
                    max_runs=raw.max_production_limit,
                    materials=tuple(
                        Material(type_id=m.type_id, quantity=m.quantity)
                        for m in manufacturing.materials or ()
                    ),
                    manufacturing_seconds=manufacturing.time,
                    copying_seconds=None if copying is None else copying.time,
                    science_skills=science_skills,
                    copying_materials=tuple(
                        Material(type_id=m.type_id, quantity=m.quantity)
                        for m in (
                            copying.materials or () if copying is not None else ()
                        )
                    ),
                )
            reaction = raw.activities.get("reaction")
            if reaction is not None:
                reactions.update(p.type_id for p in reaction.products or ())
            invention = raw.activities.get("invention")
            if invention is not None:
                for p in invention.products or ():
                    if p.probability is None:
                        continue
                    inventions.append(
                        Invention(
                            source_blueprint_id=raw.blueprint_type_id,
                            target_blueprint_id=p.type_id,
                            base_probability=D(str(p.probability)),
                            licensed_runs=p.quantity,
                            seconds=invention.time,
                            materials=tuple(
                                Material(type_id=m.type_id, quantity=m.quantity)
                                for m in invention.materials or ()
                            ),
                        )
                    )
        data = Inputs(
            items=items,
            blueprints=bps,
            inventions=tuple(inventions),
            originals=tuple(
                Original(
                    blueprint_id=r.type_id,
                    item_id=r.item_id,
                    me=r.material_efficiency,
                    te=r.time_efficiency,
                    quantity=r.quantity,
                )
                for r in owned.records.values()
                if r.quantity == -1 or r.quantity > 0
            ),
            reaction_products=reactions,
            adjusted_prices={
                t: p.adjusted_price
                for t, p in prices.records.items()
                if p.adjusted_price is not None
            },
            input_prices={},
            indices={
                activity: value
                for activity in ("manufacturing", "copying", "invention")
                if (value := getattr(system_indices, activity)) is not None
            },
            markets={},
            scope=f"Corporation {corporation_id}; stored snapshots",
            sources=[
                source(prices, label="CCP adjusted prices"),
                source(indices, label=f"{system_name} indices ({system_id})"),
                source(owned, label=f"Corporation {corporation_id} blueprints"),
                Source(
                    label="Static database",
                    reference=release_id,
                    received_at=release_id,
                ),
            ],
            system_id=system_id,
            system_name=system_name,
            static_release_id=release_id,
            warnings=[
                f"History is stale only when its snapshot receipt is older than "
                f"{history_stale_days} days; history expiry timestamps do not "
                "override this threshold.",
                "The user must verify NPC station service availability; this is not an executable schedule.",
                "Whole-ISK client fee rounding and material rounding retain reference caveats.",
            ],
        )
        if history is None:
            data.warnings.append(
                "No market history database; run eve-argus fetch market-history "
                "--hubs --industry-types."
            )
        if product_ids:
            selected = tuple(sorted(set(product_ids)))
        elif selection == "sample":
            selected = select_sample(data)
        else:
            selected = select_bpo_products(
                data,
                published_blueprint_ids={
                    bp.blueprint_id
                    for bp in bps.values()
                    if bp.blueprint_id in types
                    and bp.product_id in types
                    and types[bp.blueprint_id].published is True
                    and types[bp.product_id].published is True
                },
                owned=selection == "owned",
                marketable_source_ids={
                    bp.blueprint_id
                    for bp in bps.values()
                    if bp.blueprint_id in types
                    and bp.product_id in types
                    and isinstance(types[bp.blueprint_id].market_group_id, int)
                    and isinstance(types[bp.product_id].market_group_id, int)
                },
                me=me,
                te=te,
            )
        data.scope += (
            f"; selection: {'explicit products' if product_ids else selection}"
        )
        if any(t not in items for t in selected):
            raise ValueError("Requested product type not found in static data.")
        # Bound price lookups to the selected dependency closure, including source EIV.
        planner = Planner(data)
        needed: set[int] = set()
        seen: set[int] = set()
        pi_catalog = load_catalog() if build_pi else {}

        def visit(t: int) -> None:
            if t in seen:
                return
            seen.add(t)
            pi_material = pi_catalog.get(t)
            if pi_material is not None and pi_material.tier >= Tier.P2:
                for ingredient in pi_material.inputs:
                    needed.add(ingredient.type_id)
                    visit(ingredient.type_id)
            for bp in planner.routes.get(t, ()):
                needed.update(m.type_id for m in bp.copying_materials)
                for m in bp.materials:
                    needed.add(m.type_id)
                    visit(m.type_id)
                for route in planner.inventions_by_target.get(bp.blueprint_id, ()):
                    needed.update(m.type_id for m in route.materials)
                    source_bp = bps.get(route.source_blueprint_id)
                    if source_bp:
                        visit(source_bp.product_id)

        selected_set = set(selected)

        for t in selected:
            visit(t)
        for hub in MARKET_HUBS:
            responses = dynamic_read.market_orders_responses(dynamic, hub.region_id)
            response = responses[0] if responses else None
            if response is None:
                data.warnings.append(
                    f"Missing {hub.system_name} orders; run eve-argus fetch market-orders."
                )
            else:
                data.sources.append(
                    source(response, label=f"{hub.system_name} station orders")
                )
            for t in sorted(
                selected_set | (needed if hub.system_name == "Jita" else set())
            ):
                buy, sell = (
                    (None, None)
                    if response is None
                    else dynamic_read.calculate_market_order_summary(
                        dynamic,
                        response.response_metadata_id,
                        type_id=t,
                        location_id=hub.station_id,
                    )
                )
                if hub.system_name == "Jita" and sell is not None:
                    data.input_prices[t] = sell.five_price
                if t not in selected_set:
                    continue
                market = (
                    history_market(
                        history,
                        region_id=hub.region_id,
                        station_id=hub.station_id,
                        type_id=t,
                        sources=data.sources,
                        before=generated_at.date().isoformat(),
                        history_stale_days=history_stale_days,
                    )
                    if history is not None
                    else Market(station_id=hub.station_id, type_id=t)
                )
                data.markets[hub.station_id, t] = replace(
                    market,
                    buy=None if buy is None else buy.five_price,
                    sell=None if sell is None else sell.five_price,
                    buy_depth=None if buy is None else buy.five_items,
                    sell_depth=None if sell is None else sell.five_items,
                )
        if history is not None and any(
            market.daily_sales is None for market in data.markets.values()
        ):
            data.warnings.append(
                "Some product histories are unavailable; run "
                "eve-argus fetch market-history --hubs --industry-types."
            )
        return data, tuple(selected)
