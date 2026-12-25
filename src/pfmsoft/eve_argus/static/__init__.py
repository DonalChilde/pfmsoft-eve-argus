"""Argus-owned static imports, offline activation and read-only snapshots."""

from pfmsoft.eve_argus.static.catalog import (
    ImportedRelease,
    ImportReport,
    RetainedGeneration,
    active_generation,
    import_report,
    list_generations,
    list_import_reports,
    select_release,
)
from pfmsoft.eve_argus.static.importer import ReleaseSource, import_release
from pfmsoft.eve_argus.static.metadata import (
    SUPPORTED_DATASETS,
    SUPPORTED_SDE_BUILD_NUMBER,
    SUPPORTED_SDE_RELEASE_ID,
)
from pfmsoft.eve_argus.static.models import (
    CategoryRecord,
    GroupRecord,
    IndustryActivityRecord,
    MarketGroupRecord,
    MaterialRecord,
    MetaGroupColor,
    MetaGroupRecord,
    Position2D,
    Position3D,
    RandomizedMaterialRecord,
    RegionRecord,
    SchemaComparison,
    SolarSystemRecord,
    TranslationFallback,
    TypeMaterialsRecord,
    TypeRecord,
)
from pfmsoft.eve_argus.static.preflight import (
    SchemaChange,
    SchemaFieldChange,
    SchemaPreflightReport,
    SchemaTableChange,
    check_source_schema,
)
from pfmsoft.eve_argus.static.read_snapshot import ArgusSnapshot, open_static_snapshot
from pfmsoft.eve_argus.static.settings import StaticSettings
from pfmsoft.eve_argus.static.source import open_release_source

__all__ = [
    "SUPPORTED_DATASETS",
    "SUPPORTED_SDE_BUILD_NUMBER",
    "SUPPORTED_SDE_RELEASE_ID",
    "ArgusSnapshot",
    "CategoryRecord",
    "GroupRecord",
    "ImportReport",
    "ImportedRelease",
    "IndustryActivityRecord",
    "MaterialRecord",
    "MarketGroupRecord",
    "MetaGroupColor",
    "MetaGroupRecord",
    "Position2D",
    "Position3D",
    "RandomizedMaterialRecord",
    "RegionRecord",
    "ReleaseSource",
    "RetainedGeneration",
    "SchemaChange",
    "SchemaComparison",
    "SolarSystemRecord",
    "SchemaFieldChange",
    "SchemaPreflightReport",
    "SchemaTableChange",
    "StaticSettings",
    "TranslationFallback",
    "TypeMaterialsRecord",
    "TypeRecord",
    "active_generation",
    "check_source_schema",
    "import_release",
    "import_report",
    "list_generations",
    "list_import_reports",
    "open_release_source",
    "open_static_snapshot",
    "select_release",
]
