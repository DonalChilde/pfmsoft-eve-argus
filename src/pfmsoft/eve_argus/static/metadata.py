"""Application-supported SDE identity and packaged official schema comparison."""

import json
from collections.abc import Mapping
from importlib.resources import files

from pfmsoft.eve_argus.static.models import SchemaComparison

SUPPORTED_SDE_RELEASE_ID = "20261217T111834Z"
SUPPORTED_SDE_BUILD_NUMBER = 3857798
SUPPORTED_DATASETS = (
    "marketGroups",
    "types",
    "groups",
    "categories",
    "metaGroups",
    "mapRegions",
    "mapSolarSystems",
    "industryActivities",
    "typeMaterials",
    "blueprints",
)


def supported_schemas() -> dict[str, dict[str, object]]:
    """Load the packaged official schemas supported by the importer."""
    root = files("pfmsoft.eve_argus.static").joinpath("schemas", "supported")
    result: dict[str, dict[str, object]] = {}
    for dataset in SUPPORTED_DATASETS:
        value = json.loads(root.joinpath(f"{dataset}.json").read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError(f"Packaged schema for {dataset} is not an object.")
        result[dataset] = value
    return result


def _schemas_equal(left: object, right: object) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(
            _schemas_equal(value, right[key]) for key, value in left.items()
        )
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(
            _schemas_equal(a, b) for a, b in zip(left, right, strict=True)
        )
    return left == right


def _compare_schemas(
    candidate: Mapping[str, object],
    *,
    baseline: Mapping[str, object],
    datasets: tuple[str, ...],
) -> SchemaComparison:
    matched: list[str] = []
    changed: list[str] = []
    missing: list[str] = []
    for dataset in datasets:
        if dataset not in baseline:
            raise ValueError(f"Unsupported schema comparison dataset: {dataset}")
        schema = baseline[dataset]
        if dataset not in candidate:
            missing.append(dataset)
        elif not _schemas_equal(candidate[dataset], schema):
            changed.append(dataset)
        else:
            matched.append(dataset)
    return SchemaComparison(
        matched=tuple(matched), changed=tuple(changed), missing=tuple(missing)
    )


def check_schemas(
    candidate: Mapping[str, object], *, datasets: tuple[str, ...] | None = None
) -> SchemaComparison:
    """Compare parsed schema structures; do not infer semantic compatibility."""
    baseline = supported_schemas()
    selected = tuple(baseline) if datasets is None else tuple(dict.fromkeys(datasets))
    return _compare_schemas(candidate, baseline=baseline, datasets=selected)
