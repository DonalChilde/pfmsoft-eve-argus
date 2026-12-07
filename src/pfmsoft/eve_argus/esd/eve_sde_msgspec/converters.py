"""Generated SDE record converters.

Release: 20261207T110646Z
Build: 3787317
Format: msgspec
"""

import msgspec

from . import models

RELEASE_ID: str = "20261207T110646Z"
BUILD_NUMBER: int = 3787317
RELEASE_DATE: str = "2026-12-07T11:06:46Z"


def _changes(record: dict[str, object]) -> models.ChangesRecord:
    """Convert a _changes record."""
    return msgspec.convert(record, type=models.ChangesRecord)


def _schemaChangelog(record: dict[str, object]) -> models.SchemaChangelogRecord:
    """Convert a _schemaChangelog record."""
    return msgspec.convert(record, type=models.SchemaChangelogRecord)


def _sde(record: dict[str, object]) -> models.SdeRecord:
    """Convert a _sde record."""
    return msgspec.convert(record, type=models.SdeRecord)


def accountingEntryTypes(
    record: dict[str, object],
) -> models.AccountingEntryTypesRecord:
    """Convert a accountingEntryTypes record."""
    return msgspec.convert(record, type=models.AccountingEntryTypesRecord)


def agentTypes(record: dict[str, object]) -> models.AgentTypesRecord:
    """Convert a agentTypes record."""
    return msgspec.convert(record, type=models.AgentTypesRecord)


def agentsInSpace(record: dict[str, object]) -> models.AgentsInSpaceRecord:
    """Convert a agentsInSpace record."""
    return msgspec.convert(record, type=models.AgentsInSpaceRecord)


def ancestries(record: dict[str, object]) -> models.AncestriesRecord:
    """Convert a ancestries record."""
    return msgspec.convert(record, type=models.AncestriesRecord)


def appliedProximityEffects(
    record: dict[str, object],
) -> models.AppliedProximityEffectsRecord:
    """Convert a appliedProximityEffects record."""
    return msgspec.convert(record, type=models.AppliedProximityEffectsRecord)


def archetypes(record: dict[str, object]) -> models.ArchetypesRecord:
    """Convert a archetypes record."""
    return msgspec.convert(record, type=models.ArchetypesRecord)


def bloodlines(record: dict[str, object]) -> models.BloodlinesRecord:
    """Convert a bloodlines record."""
    return msgspec.convert(record, type=models.BloodlinesRecord)


def blueprints(record: dict[str, object]) -> models.BlueprintsRecord:
    """Convert a blueprints record."""
    return msgspec.convert(record, type=models.BlueprintsRecord)


def categories(record: dict[str, object]) -> models.CategoriesRecord:
    """Convert a categories record."""
    return msgspec.convert(record, type=models.CategoriesRecord)


def certificates(record: dict[str, object]) -> models.CertificatesRecord:
    """Convert a certificates record."""
    return msgspec.convert(record, type=models.CertificatesRecord)


def characterAttributes(record: dict[str, object]) -> models.CharacterAttributesRecord:
    """Convert a characterAttributes record."""
    return msgspec.convert(record, type=models.CharacterAttributesRecord)


def characterTitles(record: dict[str, object]) -> models.CharacterTitlesRecord:
    """Convert a characterTitles record."""
    return msgspec.convert(record, type=models.CharacterTitlesRecord)


def cloneGrades(record: dict[str, object]) -> models.CloneGradesRecord:
    """Convert a cloneGrades record."""
    return msgspec.convert(record, type=models.CloneGradesRecord)


def compressibleTypes(record: dict[str, object]) -> models.CompressibleTypesRecord:
    """Convert a compressibleTypes record."""
    return msgspec.convert(record, type=models.CompressibleTypesRecord)


def contrabandTypes(record: dict[str, object]) -> models.ContrabandTypesRecord:
    """Convert a contrabandTypes record."""
    return msgspec.convert(record, type=models.ContrabandTypesRecord)


def controlTowerResources(
    record: dict[str, object],
) -> models.ControlTowerResourcesRecord:
    """Convert a controlTowerResources record."""
    return msgspec.convert(record, type=models.ControlTowerResourcesRecord)


def corporationActivities(
    record: dict[str, object],
) -> models.CorporationActivitiesRecord:
    """Convert a corporationActivities record."""
    return msgspec.convert(record, type=models.CorporationActivitiesRecord)


def corporationRoleGroups(
    record: dict[str, object],
) -> models.CorporationRoleGroupsRecord:
    """Convert a corporationRoleGroups record."""
    return msgspec.convert(record, type=models.CorporationRoleGroupsRecord)


def corporationRoles(record: dict[str, object]) -> models.CorporationRolesRecord:
    """Convert a corporationRoles record."""
    return msgspec.convert(record, type=models.CorporationRolesRecord)


def dbuffCollections(record: dict[str, object]) -> models.DbuffCollectionsRecord:
    """Convert a dbuffCollections record."""
    return msgspec.convert(record, type=models.DbuffCollectionsRecord)


def dogmaAttributeCategories(
    record: dict[str, object],
) -> models.DogmaAttributeCategoriesRecord:
    """Convert a dogmaAttributeCategories record."""
    return msgspec.convert(record, type=models.DogmaAttributeCategoriesRecord)


def dogmaAttributes(record: dict[str, object]) -> models.DogmaAttributesRecord:
    """Convert a dogmaAttributes record."""
    return msgspec.convert(record, type=models.DogmaAttributesRecord)


def dogmaEffects(record: dict[str, object]) -> models.DogmaEffectsRecord:
    """Convert a dogmaEffects record."""
    return msgspec.convert(record, type=models.DogmaEffectsRecord)


def dogmaUnits(record: dict[str, object]) -> models.DogmaUnitsRecord:
    """Convert a dogmaUnits record."""
    return msgspec.convert(record, type=models.DogmaUnitsRecord)


def dungeons(record: dict[str, object]) -> models.DungeonsRecord:
    """Convert a dungeons record."""
    return msgspec.convert(record, type=models.DungeonsRecord)


def dynamicItemAttributes(
    record: dict[str, object],
) -> models.DynamicItemAttributesRecord:
    """Convert a dynamicItemAttributes record."""
    return msgspec.convert(record, type=models.DynamicItemAttributesRecord)


def epicArcs(record: dict[str, object]) -> models.EpicArcsRecord:
    """Convert a epicArcs record."""
    return msgspec.convert(record, type=models.EpicArcsRecord)


def expertSystems(record: dict[str, object]) -> models.ExpertSystemsRecord:
    """Convert a expertSystems record."""
    return msgspec.convert(record, type=models.ExpertSystemsRecord)


def factions(record: dict[str, object]) -> models.FactionsRecord:
    """Convert a factions record."""
    return msgspec.convert(record, type=models.FactionsRecord)


def fighterAbilities(record: dict[str, object]) -> models.FighterAbilitiesRecord:
    """Convert a fighterAbilities record."""
    return msgspec.convert(record, type=models.FighterAbilitiesRecord)


def fighterAbilitiesByType(
    record: dict[str, object],
) -> models.FighterAbilitiesByTypeRecord:
    """Convert a fighterAbilitiesByType record."""
    return msgspec.convert(record, type=models.FighterAbilitiesByTypeRecord)


def freelanceJobSchemas(record: dict[str, object]) -> models.FreelanceJobSchemasRecord:
    """Convert a freelanceJobSchemas record."""
    return msgspec.convert(record, type=models.FreelanceJobSchemasRecord)


def graphicMaterialSets(record: dict[str, object]) -> models.GraphicMaterialSetsRecord:
    """Convert a graphicMaterialSets record."""
    return msgspec.convert(record, type=models.GraphicMaterialSetsRecord)


def graphics(record: dict[str, object]) -> models.GraphicsRecord:
    """Convert a graphics record."""
    return msgspec.convert(record, type=models.GraphicsRecord)


def groups(record: dict[str, object]) -> models.GroupsRecord:
    """Convert a groups record."""
    return msgspec.convert(record, type=models.GroupsRecord)


def icons(record: dict[str, object]) -> models.IconsRecord:
    """Convert a icons record."""
    return msgspec.convert(record, type=models.IconsRecord)


def industryActivities(record: dict[str, object]) -> models.IndustryActivitiesRecord:
    """Convert a industryActivities record."""
    return msgspec.convert(record, type=models.IndustryActivitiesRecord)


def industryAssemblyLines(
    record: dict[str, object],
) -> models.IndustryAssemblyLinesRecord:
    """Convert a industryAssemblyLines record."""
    return msgspec.convert(record, type=models.IndustryAssemblyLinesRecord)


def industryInstallationTypes(
    record: dict[str, object],
) -> models.IndustryInstallationTypesRecord:
    """Convert a industryInstallationTypes record."""
    return msgspec.convert(record, type=models.IndustryInstallationTypesRecord)


def industryModifierSources(
    record: dict[str, object],
) -> models.IndustryModifierSourcesRecord:
    """Convert a industryModifierSources record."""
    return msgspec.convert(record, type=models.IndustryModifierSourcesRecord)


def industryTargetFilters(
    record: dict[str, object],
) -> models.IndustryTargetFiltersRecord:
    """Convert a industryTargetFilters record."""
    return msgspec.convert(record, type=models.IndustryTargetFiltersRecord)


def landmarks(record: dict[str, object]) -> models.LandmarksRecord:
    """Convert a landmarks record."""
    return msgspec.convert(record, type=models.LandmarksRecord)


def linkWithShip(record: dict[str, object]) -> models.LinkWithShipRecord:
    """Convert a linkWithShip record."""
    return msgspec.convert(record, type=models.LinkWithShipRecord)


def mapAsteroidBelts(record: dict[str, object]) -> models.MapAsteroidBeltsRecord:
    """Convert a mapAsteroidBelts record."""
    return msgspec.convert(record, type=models.MapAsteroidBeltsRecord)


def mapConstellations(record: dict[str, object]) -> models.MapConstellationsRecord:
    """Convert a mapConstellations record."""
    return msgspec.convert(record, type=models.MapConstellationsRecord)


def mapMoons(record: dict[str, object]) -> models.MapMoonsRecord:
    """Convert a mapMoons record."""
    return msgspec.convert(record, type=models.MapMoonsRecord)


def mapPlanets(record: dict[str, object]) -> models.MapPlanetsRecord:
    """Convert a mapPlanets record."""
    return msgspec.convert(record, type=models.MapPlanetsRecord)


def mapRegions(record: dict[str, object]) -> models.MapRegionsRecord:
    """Convert a mapRegions record."""
    return msgspec.convert(record, type=models.MapRegionsRecord)


def mapSecondarySuns(record: dict[str, object]) -> models.MapSecondarySunsRecord:
    """Convert a mapSecondarySuns record."""
    return msgspec.convert(record, type=models.MapSecondarySunsRecord)


def mapSolarSystems(record: dict[str, object]) -> models.MapSolarSystemsRecord:
    """Convert a mapSolarSystems record."""
    return msgspec.convert(record, type=models.MapSolarSystemsRecord)


def mapStargates(record: dict[str, object]) -> models.MapStargatesRecord:
    """Convert a mapStargates record."""
    return msgspec.convert(record, type=models.MapStargatesRecord)


def mapStars(record: dict[str, object]) -> models.MapStarsRecord:
    """Convert a mapStars record."""
    return msgspec.convert(record, type=models.MapStarsRecord)


def marketGroups(record: dict[str, object]) -> models.MarketGroupsRecord:
    """Convert a marketGroups record."""
    return msgspec.convert(record, type=models.MarketGroupsRecord)


def masteries(record: dict[str, object]) -> models.MasteriesRecord:
    """Convert a masteries record."""
    return msgspec.convert(record, type=models.MasteriesRecord)


def mercenaryTacticalOperations(
    record: dict[str, object],
) -> models.MercenaryTacticalOperationsRecord:
    """Convert a mercenaryTacticalOperations record."""
    return msgspec.convert(record, type=models.MercenaryTacticalOperationsRecord)


def metaGroups(record: dict[str, object]) -> models.MetaGroupsRecord:
    """Convert a metaGroups record."""
    return msgspec.convert(record, type=models.MetaGroupsRecord)


def metenoxMoonDrill(record: dict[str, object]) -> models.MetenoxMoonDrillRecord:
    """Convert a metenoxMoonDrill record."""
    return msgspec.convert(record, type=models.MetenoxMoonDrillRecord)


def militaryCampaignObjectives(
    record: dict[str, object],
) -> models.MilitaryCampaignObjectivesRecord:
    """Convert a militaryCampaignObjectives record."""
    return msgspec.convert(record, type=models.MilitaryCampaignObjectivesRecord)


def militaryCampaigns(record: dict[str, object]) -> models.MilitaryCampaignsRecord:
    """Convert a militaryCampaigns record."""
    return msgspec.convert(record, type=models.MilitaryCampaignsRecord)


def missions(record: dict[str, object]) -> models.MissionsRecord:
    """Convert a missions record."""
    return msgspec.convert(record, type=models.MissionsRecord)


def notificationTypes(record: dict[str, object]) -> models.NotificationTypesRecord:
    """Convert a notificationTypes record."""
    return msgspec.convert(record, type=models.NotificationTypesRecord)


def npcCharacters(record: dict[str, object]) -> models.NpcCharactersRecord:
    """Convert a npcCharacters record."""
    return msgspec.convert(record, type=models.NpcCharactersRecord)


def npcCorporationDivisions(
    record: dict[str, object],
) -> models.NpcCorporationDivisionsRecord:
    """Convert a npcCorporationDivisions record."""
    return msgspec.convert(record, type=models.NpcCorporationDivisionsRecord)


def npcCorporations(record: dict[str, object]) -> models.NpcCorporationsRecord:
    """Convert a npcCorporations record."""
    return msgspec.convert(record, type=models.NpcCorporationsRecord)


def npcStations(record: dict[str, object]) -> models.NpcStationsRecord:
    """Convert a npcStations record."""
    return msgspec.convert(record, type=models.NpcStationsRecord)


def planetResources(record: dict[str, object]) -> models.PlanetResourcesRecord:
    """Convert a planetResources record."""
    return msgspec.convert(record, type=models.PlanetResourcesRecord)


def planetSchematics(record: dict[str, object]) -> models.PlanetSchematicsRecord:
    """Convert a planetSchematics record."""
    return msgspec.convert(record, type=models.PlanetSchematicsRecord)


def proximityTrap(record: dict[str, object]) -> models.ProximityTrapRecord:
    """Convert a proximityTrap record."""
    return msgspec.convert(record, type=models.ProximityTrapRecord)


def races(record: dict[str, object]) -> models.RacesRecord:
    """Convert a races record."""
    return msgspec.convert(record, type=models.RacesRecord)


def schoolMap(record: dict[str, object]) -> models.SchoolMapRecord:
    """Convert a schoolMap record."""
    return msgspec.convert(record, type=models.SchoolMapRecord)


def schools(record: dict[str, object]) -> models.SchoolsRecord:
    """Convert a schools record."""
    return msgspec.convert(record, type=models.SchoolsRecord)


def shipTreeElements(record: dict[str, object]) -> models.ShipTreeElementsRecord:
    """Convert a shipTreeElements record."""
    return msgspec.convert(record, type=models.ShipTreeElementsRecord)


def shipTreeFactions(record: dict[str, object]) -> models.ShipTreeFactionsRecord:
    """Convert a shipTreeFactions record."""
    return msgspec.convert(record, type=models.ShipTreeFactionsRecord)


def shipTreeGroups(record: dict[str, object]) -> models.ShipTreeGroupsRecord:
    """Convert a shipTreeGroups record."""
    return msgspec.convert(record, type=models.ShipTreeGroupsRecord)


def skillPlans(record: dict[str, object]) -> models.SkillPlansRecord:
    """Convert a skillPlans record."""
    return msgspec.convert(record, type=models.SkillPlansRecord)


def skinLicenses(record: dict[str, object]) -> models.SkinLicensesRecord:
    """Convert a skinLicenses record."""
    return msgspec.convert(record, type=models.SkinLicensesRecord)


def skinMaterials(record: dict[str, object]) -> models.SkinMaterialsRecord:
    """Convert a skinMaterials record."""
    return msgspec.convert(record, type=models.SkinMaterialsRecord)


def skinrComponentCategories(
    record: dict[str, object],
) -> models.SkinrComponentCategoriesRecord:
    """Convert a skinrComponentCategories record."""
    return msgspec.convert(record, type=models.SkinrComponentCategoriesRecord)


def skinrComponentPointValues(
    record: dict[str, object],
) -> models.SkinrComponentPointValuesRecord:
    """Convert a skinrComponentPointValues record."""
    return msgspec.convert(record, type=models.SkinrComponentPointValuesRecord)


def skinrComponentRarities(
    record: dict[str, object],
) -> models.SkinrComponentRaritiesRecord:
    """Convert a skinrComponentRarities record."""
    return msgspec.convert(record, type=models.SkinrComponentRaritiesRecord)


def skinrComponents(record: dict[str, object]) -> models.SkinrComponentsRecord:
    """Convert a skinrComponents record."""
    return msgspec.convert(record, type=models.SkinrComponentsRecord)


def skinrSlotCategories(record: dict[str, object]) -> models.SkinrSlotCategoriesRecord:
    """Convert a skinrSlotCategories record."""
    return msgspec.convert(record, type=models.SkinrSlotCategoriesRecord)


def skinrSlotConfigurations(
    record: dict[str, object],
) -> models.SkinrSlotConfigurationsRecord:
    """Convert a skinrSlotConfigurations record."""
    return msgspec.convert(record, type=models.SkinrSlotConfigurationsRecord)


def skinrSlotNames(record: dict[str, object]) -> models.SkinrSlotNamesRecord:
    """Convert a skinrSlotNames record."""
    return msgspec.convert(record, type=models.SkinrSlotNamesRecord)


def skinrSlots(record: dict[str, object]) -> models.SkinrSlotsRecord:
    """Convert a skinrSlots record."""
    return msgspec.convert(record, type=models.SkinrSlotsRecord)


def skinrSlotsToMaterials(
    record: dict[str, object],
) -> models.SkinrSlotsToMaterialsRecord:
    """Convert a skinrSlotsToMaterials record."""
    return msgspec.convert(record, type=models.SkinrSlotsToMaterialsRecord)


def skinrTierThresholds(record: dict[str, object]) -> models.SkinrTierThresholdsRecord:
    """Convert a skinrTierThresholds record."""
    return msgspec.convert(record, type=models.SkinrTierThresholdsRecord)


def skins(record: dict[str, object]) -> models.SkinsRecord:
    """Convert a skins record."""
    return msgspec.convert(record, type=models.SkinsRecord)


def sovereigntyUpgrades(record: dict[str, object]) -> models.SovereigntyUpgradesRecord:
    """Convert a sovereigntyUpgrades record."""
    return msgspec.convert(record, type=models.SovereigntyUpgradesRecord)


def stationOperations(record: dict[str, object]) -> models.StationOperationsRecord:
    """Convert a stationOperations record."""
    return msgspec.convert(record, type=models.StationOperationsRecord)


def stationServices(record: dict[str, object]) -> models.StationServicesRecord:
    """Convert a stationServices record."""
    return msgspec.convert(record, type=models.StationServicesRecord)


def stationStandingsRestrictions(
    record: dict[str, object],
) -> models.StationStandingsRestrictionsRecord:
    """Convert a stationStandingsRestrictions record."""
    return msgspec.convert(record, type=models.StationStandingsRestrictionsRecord)


def systemDbuffEmitters(record: dict[str, object]) -> models.SystemDbuffEmittersRecord:
    """Convert a systemDbuffEmitters record."""
    return msgspec.convert(record, type=models.SystemDbuffEmittersRecord)


def systemWideEffects(record: dict[str, object]) -> models.SystemWideEffectsRecord:
    """Convert a systemWideEffects record."""
    return msgspec.convert(record, type=models.SystemWideEffectsRecord)


def translationLanguages(
    record: dict[str, object],
) -> models.TranslationLanguagesRecord:
    """Convert a translationLanguages record."""
    return msgspec.convert(record, type=models.TranslationLanguagesRecord)


def typeBonus(record: dict[str, object]) -> models.TypeBonusRecord:
    """Convert a typeBonus record."""
    return msgspec.convert(record, type=models.TypeBonusRecord)


def typeDogma(record: dict[str, object]) -> models.TypeDogmaRecord:
    """Convert a typeDogma record."""
    return msgspec.convert(record, type=models.TypeDogmaRecord)


def typeElements(record: dict[str, object]) -> models.TypeElementsRecord:
    """Convert a typeElements record."""
    return msgspec.convert(record, type=models.TypeElementsRecord)


def typeLists(record: dict[str, object]) -> models.TypeListsRecord:
    """Convert a typeLists record."""
    return msgspec.convert(record, type=models.TypeListsRecord)


def typeMaterials(record: dict[str, object]) -> models.TypeMaterialsRecord:
    """Convert a typeMaterials record."""
    return msgspec.convert(record, type=models.TypeMaterialsRecord)


def types(record: dict[str, object]) -> models.TypesRecord:
    """Convert a types record."""
    return msgspec.convert(record, type=models.TypesRecord)
