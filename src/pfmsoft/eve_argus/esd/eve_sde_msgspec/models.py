"""Generated SDE record models.

Release: 20261207T110646Z
Build: 3787317
Format: msgspec
"""

from enum import IntEnum
from typing import Literal

import msgspec

RELEASE_ID: str = "20261207T110646Z"
BUILD_NUMBER: int = 3787317
RELEASE_DATE: str = "2026-12-07T11:06:46Z"


# Common models


class Issuer(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """Generated schema object."""

    allianceID: int | msgspec.UnsetType = msgspec.UNSET
    characterID: int | msgspec.UnsetType = msgspec.UNSET
    corporationID: int | msgspec.UnsetType = msgspec.UNSET
    factionID: int | msgspec.UnsetType = msgspec.UNSET


class Localized(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """Generated schema object."""

    de: str | msgspec.UnsetType = msgspec.UNSET
    en: str
    es: str | msgspec.UnsetType = msgspec.UNSET
    fr: str | msgspec.UnsetType = msgspec.UNSET
    ja: str | msgspec.UnsetType = msgspec.UNSET
    ko: str | msgspec.UnsetType = msgspec.UNSET
    ru: str | msgspec.UnsetType = msgspec.UNSET
    zh: str | msgspec.UnsetType = msgspec.UNSET


# Dataset models


class _changes_Keys(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    ints: list[int]
    strings: list[str]


class _changes_Table(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    added: _changes_Keys | msgspec.UnsetType = msgspec.UNSET
    changed: _changes_Keys | msgspec.UnsetType = msgspec.UNSET
    changedLocalization: _changes_Keys | msgspec.UnsetType = msgspec.UNSET
    fileAdded: bool | msgspec.UnsetType = msgspec.UNSET
    fileRemoved: bool | msgspec.UnsetType = msgspec.UNSET
    fileRenamed: bool | msgspec.UnsetType = msgspec.UNSET
    removed: _changes_Keys | msgspec.UnsetType = msgspec.UNSET
    schemaChanged: bool | msgspec.UnsetType = msgspec.UNSET
    table: str


class _schemaChangelog_ChangedField(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    change: str | msgspec.UnsetType = msgspec.UNSET
    field: str
    renamedFrom: str | msgspec.UnsetType = msgspec.UNSET


class _schemaChangelog_ChangedTable(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    change: str | msgspec.UnsetType = msgspec.UNSET
    fields: list[_schemaChangelog_ChangedField]
    renamedFrom: str | msgspec.UnsetType = msgspec.UNSET
    table: str


class AccountingEntryTypesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    accountingEntryTypeID: int
    description: Localized | msgspec.UnsetType = msgspec.UNSET
    internalName: str
    journalMessage: Localized | msgspec.UnsetType = msgspec.UNSET
    name: Localized


class AgentsInSpaceRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    agentID: int
    dungeonID: int
    solarSystemID: int
    spawnPointID: int
    typeID: int


class AgentTypesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    agentTypeID: int
    name: str


class AncestriesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    ancestryID: int
    bloodlineID: int
    charisma: int
    description: Localized | msgspec.UnsetType = msgspec.UNSET
    iconID: int | msgspec.UnsetType = msgspec.UNSET
    intelligence: int
    memory: int
    name: Localized | msgspec.UnsetType = msgspec.UNSET
    perception: int
    shortDescription: str | msgspec.UnsetType = msgspec.UNSET
    willpower: int


class appliedProximityEffects_AppliedProximityEffectsDbuffs(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    dbuffID: int
    value: int | float


class AppliedProximityEffectsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    dbuffs: (
        list[appliedProximityEffects_AppliedProximityEffectsDbuffs] | msgspec.UnsetType
    ) = msgspec.UNSET
    delaySeconds: int | msgspec.UnsetType = msgspec.UNSET
    radius: int | msgspec.UnsetType = msgspec.UNSET
    typeID: int


class ArchetypesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    archetypeID: int
    description: Localized | msgspec.UnsetType = msgspec.UNSET
    title: Localized | msgspec.UnsetType = msgspec.UNSET


class BloodlinesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    bloodlineID: int
    charisma: int
    corporationID: int
    description: Localized | msgspec.UnsetType = msgspec.UNSET
    iconID: int | msgspec.UnsetType = msgspec.UNSET
    intelligence: int
    memory: int
    name: Localized
    perception: int
    raceID: int
    willpower: int


class blueprints_Activity(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    materials: list[blueprints_Material] | msgspec.UnsetType = msgspec.UNSET
    skills: list[blueprints_Skill] | msgspec.UnsetType = msgspec.UNSET
    time: int


class blueprints_BlueprintsActivities(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    copying: blueprints_Activity | msgspec.UnsetType = msgspec.UNSET
    invention: blueprints_InventionActivity | msgspec.UnsetType = msgspec.UNSET
    manufacturing: blueprints_ProductionActivity | msgspec.UnsetType = msgspec.UNSET
    reaction: blueprints_ProductionActivity | msgspec.UnsetType = msgspec.UNSET
    research_material: blueprints_Activity | msgspec.UnsetType = msgspec.UNSET
    research_time: blueprints_Activity | msgspec.UnsetType = msgspec.UNSET


class blueprints_InventionActivity(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    materials: list[blueprints_Material] | msgspec.UnsetType = msgspec.UNSET
    products: list[blueprints_InventionProduct] | msgspec.UnsetType = msgspec.UNSET
    skills: list[blueprints_Skill] | msgspec.UnsetType = msgspec.UNSET
    time: int


class blueprints_InventionProduct(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    probability: int | float | msgspec.UnsetType = msgspec.UNSET
    quantity: int
    typeID: int


class blueprints_Material(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    quantity: int
    typeID: int


class blueprints_Product(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    quantity: int
    typeID: int


class blueprints_ProductionActivity(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    materials: list[blueprints_Material] | msgspec.UnsetType = msgspec.UNSET
    products: list[blueprints_Product] | msgspec.UnsetType = msgspec.UNSET
    skills: list[blueprints_Skill] | msgspec.UnsetType = msgspec.UNSET
    time: int


class blueprints_Skill(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    level: int
    typeID: int


class BlueprintsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    activities: blueprints_BlueprintsActivities
    blueprintTypeID: int
    maxProductionLimit: int


class CategoriesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    categoryID: int
    iconID: int | msgspec.UnsetType = msgspec.UNSET
    name: Localized
    published: bool


class certificates_CertificatesSkillTypes(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    advanced: int
    basic: int
    elite: int
    improved: int
    standard: int
    typeID: int


class CertificatesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    certificateID: int
    description: Localized
    groupID: int
    name: Localized
    recommendedFor: list[int] | msgspec.UnsetType = msgspec.UNSET
    skillTypes: list[certificates_CertificatesSkillTypes]


class ChangesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    comparedWith: str
    tables: list[_changes_Table]


class CharacterAttributesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    attributeID: int
    description: str
    iconID: int
    name: Localized
    notes: str
    shortDescription: str


class CharacterTitlesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    name: Localized
    titleID: str


class cloneGrades_CloneGradesSkills(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    level: int
    typeID: int


class CloneGradesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    cloneGradeID: int
    name: str
    skills: list[cloneGrades_CloneGradesSkills]


class CompressibleTypesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    compressedTypeID: int
    typeID: int


class contrabandTypes_ContrabandTypesFactions(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    attackMinSec: int | float
    confiscateMinSec: int | float
    factionID: int
    fineByValue: int | float
    standingLoss: int | float


class ContrabandTypesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    factions: list[contrabandTypes_ContrabandTypesFactions]
    typeID: int


class controlTowerResources_ControlTowerResourcesResources(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    factionID: int | msgspec.UnsetType = msgspec.UNSET
    minSecurityLevel: int | float | msgspec.UnsetType = msgspec.UNSET
    purpose: int
    quantity: int
    resourceTypeID: int


class ControlTowerResourcesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    resources: list[controlTowerResources_ControlTowerResourcesResources]
    typeID: int


class CorporationActivitiesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    activityID: int
    name: Localized


class CorporationRoleGroupsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    appliesTo: str
    appliesToGrantable: str
    isDivisional: bool
    isLocational: bool
    name: Localized
    roleGroupID: int


class CorporationRolesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    description: Localized | msgspec.UnsetType = msgspec.UNSET
    name: Localized
    roleGroupIDs: list[int]
    roleID: int
    shortName: str


class dbuffCollections_DbuffCollectionsItemModifiers(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    dogmaAttributeID: int


class dbuffCollections_DbuffCollectionsLocationGroupModifiers(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    dogmaAttributeID: int
    groupID: int


class dbuffCollections_DbuffCollectionsLocationModifiers(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    dogmaAttributeID: int


class dbuffCollections_DbuffCollectionsLocationRequiredSkillModifiers(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    dogmaAttributeID: int
    skillID: int


class DbuffCollectionsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    aggregateMode: str
    dbuffCollectionID: int
    developerDescription: str
    displayName: Localized | msgspec.UnsetType = msgspec.UNSET
    itemModifiers: list[dbuffCollections_DbuffCollectionsItemModifiers]
    locationGroupModifiers: list[
        dbuffCollections_DbuffCollectionsLocationGroupModifiers
    ]
    locationModifiers: list[dbuffCollections_DbuffCollectionsLocationModifiers]
    locationRequiredSkillModifiers: list[
        dbuffCollections_DbuffCollectionsLocationRequiredSkillModifiers
    ]
    operationName: str
    showOutputValueInUI: str


class DogmaAttributeCategoriesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    categoryID: int
    description: str | msgspec.UnsetType = msgspec.UNSET
    name: str


class DogmaAttributesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    attributeCategoryID: int | msgspec.UnsetType = msgspec.UNSET
    attributeID: int
    chargeRechargeTimeID: int | msgspec.UnsetType = msgspec.UNSET
    dataType: dogmaAttributes_DataType
    defaultValue: int | float
    description: str | msgspec.UnsetType = msgspec.UNSET
    displayName: Localized | msgspec.UnsetType = msgspec.UNSET
    displayWhenZero: bool | msgspec.UnsetType = msgspec.UNSET
    highIsGood: bool
    iconID: int | msgspec.UnsetType = msgspec.UNSET
    maxAttributeID: int | msgspec.UnsetType = msgspec.UNSET
    minAttributeID: int | msgspec.UnsetType = msgspec.UNSET
    name: str
    published: bool
    stackable: bool
    tooltipDescription: Localized | msgspec.UnsetType = msgspec.UNSET
    tooltipTitle: Localized | msgspec.UnsetType = msgspec.UNSET
    unitID: int | msgspec.UnsetType = msgspec.UNSET


class dogmaEffects_DogmaEffectsModifierInfo(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    domain: dogmaEffects_DogmaEffectsModifierInfo_Domain
    effectID: int | msgspec.UnsetType = msgspec.UNSET
    func: dogmaEffects_DogmaEffectsModifierInfo_Func
    groupID: int | msgspec.UnsetType = msgspec.UNSET
    modifiedAttributeID: int | msgspec.UnsetType = msgspec.UNSET
    modifyingAttributeID: int | msgspec.UnsetType = msgspec.UNSET
    operation: dogmaEffects_DogmaEffectsModifierInfo_Operation | msgspec.UnsetType = (
        msgspec.UNSET
    )
    skillTypeID: int | msgspec.UnsetType = msgspec.UNSET


class DogmaEffectsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    description: Localized | msgspec.UnsetType = msgspec.UNSET
    disallowAutoRepeat: bool
    dischargeAttributeID: int | msgspec.UnsetType = msgspec.UNSET
    displayName: Localized | msgspec.UnsetType = msgspec.UNSET
    distribution: dogmaEffects_Distribution | msgspec.UnsetType = msgspec.UNSET
    durationAttributeID: int | msgspec.UnsetType = msgspec.UNSET
    effectCategoryID: dogmaEffects_EffectCategoryID
    effectID: int
    electronicChance: bool
    falloffAttributeID: int | msgspec.UnsetType = msgspec.UNSET
    fittingUsageChanceAttributeID: int | msgspec.UnsetType = msgspec.UNSET
    guid: str | msgspec.UnsetType = msgspec.UNSET
    iconID: int | msgspec.UnsetType = msgspec.UNSET
    isAssistance: bool
    isOffensive: bool
    isWarpSafe: bool
    modifierInfo: list[dogmaEffects_DogmaEffectsModifierInfo] | msgspec.UnsetType = (
        msgspec.UNSET
    )
    name: str
    npcActivationChanceAttributeID: int | msgspec.UnsetType = msgspec.UNSET
    npcUsageChanceAttributeID: int | msgspec.UnsetType = msgspec.UNSET
    propulsionChance: bool
    published: bool
    rangeAttributeID: int | msgspec.UnsetType = msgspec.UNSET
    rangeChance: bool
    resistanceAttributeID: int | msgspec.UnsetType = msgspec.UNSET
    trackingSpeedAttributeID: int | msgspec.UnsetType = msgspec.UNSET


class DogmaUnitsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    description: Localized | msgspec.UnsetType = msgspec.UNSET
    displayName: Localized | msgspec.UnsetType = msgspec.UNSET
    name: str
    unitID: int


class DungeonsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    allowedShipsList: list[int]
    archetypeID: int
    description: Localized | msgspec.UnsetType = msgspec.UNSET
    dungeonID: int
    factionID: int | msgspec.UnsetType = msgspec.UNSET
    gameplayDescription: Localized | msgspec.UnsetType = msgspec.UNSET
    name: Localized


class dynamicItemAttributes_DynamicItemAttributesAttributeIDs(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    attributeID: int
    highIsGood: bool | msgspec.UnsetType = msgspec.UNSET
    max: int | float
    min: int | float


class dynamicItemAttributes_DynamicItemAttributesInputOutputMapping(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    applicableTypes: list[int]
    resultingType: int


class DynamicItemAttributesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    attributeIDs: list[dynamicItemAttributes_DynamicItemAttributesAttributeIDs]
    inputOutputMapping: list[
        dynamicItemAttributes_DynamicItemAttributesInputOutputMapping
    ]
    typeID: int


class epicArcs_EpicArcsMissions(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    agentID: int
    failMissionID: int | msgspec.UnsetType = msgspec.UNSET
    missionID: int
    nextMissions: list[int] | msgspec.UnsetType = msgspec.UNSET


class EpicArcsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    arcRestartInterval: int
    epicArcID: int
    factionID: int | msgspec.UnsetType = msgspec.UNSET
    iconID: int | msgspec.UnsetType = msgspec.UNSET
    missions: list[epicArcs_EpicArcsMissions]
    name: Localized


class expertSystems_ExpertSystemsSkillsGranted(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    level: int
    typeID: int


class ExpertSystemsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    associatedShipTypes: list[int] | msgspec.UnsetType = msgspec.UNSET
    durationDays: int
    hidden: bool
    internalName: str
    retired: bool
    skillsGranted: list[expertSystems_ExpertSystemsSkillsGranted]
    typeID: int


class FactionsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    corporationID: int | msgspec.UnsetType = msgspec.UNSET
    description: Localized | msgspec.UnsetType = msgspec.UNSET
    factionID: int
    flatLogo: str | msgspec.UnsetType = msgspec.UNSET
    flatLogoWithName: str | msgspec.UnsetType = msgspec.UNSET
    iconID: int
    memberRaces: list[int]
    militiaCorporationID: int | msgspec.UnsetType = msgspec.UNSET
    name: Localized
    shortDescription: Localized | msgspec.UnsetType = msgspec.UNSET
    sizeFactor: int | float
    solarSystemID: int
    uniqueName: bool


class fighterAbilitiesByType_FighterAbilitiesByTypeAbilitySlot0(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    abilityID: int


class fighterAbilitiesByType_FighterAbilitiesByTypeAbilitySlot1(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    abilityID: int
    cooldownSeconds: int


class fighterAbilitiesByType_FighterAbilitiesByTypeAbilitySlot2(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    abilityID: int
    charges: (
        fighterAbilitiesByType_FighterAbilitiesByTypeAbilitySlot2Charges
        | msgspec.UnsetType
    ) = msgspec.UNSET


class fighterAbilitiesByType_FighterAbilitiesByTypeAbilitySlot2Charges(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    chargeCount: int
    rearmTimeSeconds: int


class FighterAbilitiesByTypeRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    abilitySlot0: fighterAbilitiesByType_FighterAbilitiesByTypeAbilitySlot0
    abilitySlot1: fighterAbilitiesByType_FighterAbilitiesByTypeAbilitySlot1
    abilitySlot2: (
        fighterAbilitiesByType_FighterAbilitiesByTypeAbilitySlot2 | msgspec.UnsetType
    ) = msgspec.UNSET
    typeID: int


class FighterAbilitiesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    disallowInHighSec: bool
    disallowInLowSec: bool
    displayName: Localized
    fighterAbilityID: int
    iconID: int
    targetMode: str
    tooltipText: Localized | msgspec.UnsetType = msgspec.UNSET
    turretGraphicID: int | msgspec.UnsetType = msgspec.UNSET


class freelanceJobSchemas_Boolean(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    choiceLabel: Localized
    default: bool
    description: Localized
    iconID: str
    optionFalse: freelanceJobSchemas_Option
    optionTrue: freelanceJobSchemas_Option
    title: Localized


class freelanceJobSchemas_DeliveryLocation(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    acceptedValueTypes: list[str]
    description: Localized
    iconID: str
    maxEntries: int
    title: Localized
    unsetDescription: Localized | msgspec.UnsetType = msgspec.UNSET


class freelanceJobSchemas_InventoryType(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    acceptedValueTypes: list[str]
    description: Localized
    iconID: str
    title: Localized
    unsetDescription: Localized | msgspec.UnsetType = msgspec.UNSET


class freelanceJobSchemas_ItemDelivery(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    deliveryLocation: freelanceJobSchemas_DeliveryLocation
    description: Localized
    iconID: str
    inventoryType: freelanceJobSchemas_InventoryType
    title: Localized


class freelanceJobSchemas_Limit(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    description: Localized
    iconID: str
    title: Localized
    unsetDescription: Localized


class freelanceJobSchemas_Matcher(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    acceptedValueTypes: list[str]
    description: Localized
    iconID: str
    maxEntries: int
    optional: bool
    title: Localized
    type: str
    unsetDescription: Localized | msgspec.UnsetType = msgspec.UNSET


class freelanceJobSchemas_Multiplier(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    defaultValue: int | float | msgspec.UnsetType = msgspec.UNSET
    description: Localized
    iconID: str
    maxValue: int | float
    minValue: int | float
    title: Localized
    unsetDescription: Localized


class freelanceJobSchemas_Option(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    description: Localized
    title: Localized


class freelanceJobSchemas_Parameter(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    boolean: freelanceJobSchemas_Boolean | msgspec.UnsetType = msgspec.UNSET
    itemDelivery: freelanceJobSchemas_ItemDelivery | msgspec.UnsetType = msgspec.UNSET
    key: str
    matcher: freelanceJobSchemas_Matcher | msgspec.UnsetType = msgspec.UNSET


class freelanceJobSchemas_Schema(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    contentTags: list[str]
    contributionMultiplier: freelanceJobSchemas_Multiplier | msgspec.UnsetType = (
        msgspec.UNSET
    )
    description: Localized
    iconID: str
    maxContributionsPerParticipant: freelanceJobSchemas_Limit | msgspec.UnsetType = (
        msgspec.UNSET
    )
    maxProgressPerContribution: freelanceJobSchemas_Limit | msgspec.UnsetType = (
        msgspec.UNSET
    )
    name: str
    parameters: list[freelanceJobSchemas_Parameter]
    progressDescription: Localized
    rewardDescription: Localized
    targetDescription: Localized
    title: Localized


class FreelanceJobSchemasRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    major: int
    schemas: list[freelanceJobSchemas_Schema]


class graphicMaterialSets_Color(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    a: int | float
    b: int | float
    g: int | float
    r: int | float


class GraphicMaterialSetsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    colorHull: graphicMaterialSets_Color | msgspec.UnsetType = msgspec.UNSET
    colorPrimary: graphicMaterialSets_Color | msgspec.UnsetType = msgspec.UNSET
    colorSecondary: graphicMaterialSets_Color | msgspec.UnsetType = msgspec.UNSET
    colorWindow: graphicMaterialSets_Color | msgspec.UnsetType = msgspec.UNSET
    custommaterial1: str | msgspec.UnsetType = msgspec.UNSET
    custommaterial2: str | msgspec.UnsetType = msgspec.UNSET
    description: str | msgspec.UnsetType = msgspec.UNSET
    material1: str | msgspec.UnsetType = msgspec.UNSET
    material2: str | msgspec.UnsetType = msgspec.UNSET
    material3: str | msgspec.UnsetType = msgspec.UNSET
    material4: str | msgspec.UnsetType = msgspec.UNSET
    materialSetID: int
    resPathInsert: str | msgspec.UnsetType = msgspec.UNSET
    sofFactionName: str | msgspec.UnsetType = msgspec.UNSET
    sofPatternName: str | msgspec.UnsetType = msgspec.UNSET
    sofRaceHint: str | msgspec.UnsetType = msgspec.UNSET


class GraphicsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    graphicFile: str | msgspec.UnsetType = msgspec.UNSET
    graphicID: int
    iconFolder: str | msgspec.UnsetType = msgspec.UNSET
    sofFactionName: str | msgspec.UnsetType = msgspec.UNSET
    sofHullName: str | msgspec.UnsetType = msgspec.UNSET
    sofLayout: list[str] | msgspec.UnsetType = msgspec.UNSET
    sofMaterialSetID: int | msgspec.UnsetType = msgspec.UNSET
    sofRaceName: str | msgspec.UnsetType = msgspec.UNSET


class GroupsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    anchorable: bool | msgspec.UnsetType = msgspec.UNSET
    anchored: bool | msgspec.UnsetType = msgspec.UNSET
    categoryID: int
    fittableNonSingleton: bool | msgspec.UnsetType = msgspec.UNSET
    groupID: int
    iconID: int | msgspec.UnsetType = msgspec.UNSET
    name: Localized
    published: bool | msgspec.UnsetType = msgspec.UNSET
    useBasePrice: bool | msgspec.UnsetType = msgspec.UNSET


class IconsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    iconFile: str | msgspec.UnsetType = msgspec.UNSET
    iconID: int


class IndustryActivitiesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    activityID: int
    description: str
    name: str


class industryAssemblyLines_IndustryAssemblyLinesDetailsPerCategory(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    categoryID: int
    costMultiplier: int | float | msgspec.UnsetType = msgspec.UNSET
    materialMultiplier: int | float
    timeMultiplier: int | float


class industryAssemblyLines_IndustryAssemblyLinesDetailsPerGroup(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    costMultiplier: int | float | msgspec.UnsetType = msgspec.UNSET
    groupID: int
    materialMultiplier: int | float
    timeMultiplier: int | float


class industryAssemblyLines_IndustryAssemblyLinesDetailsPerTypeList(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    materialMultiplier: int | float
    timeMultiplier: int | float
    typeListID: int


class IndustryAssemblyLinesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    activityID: int
    assemblyLineID: int
    baseCostMultiplier: int | float | msgspec.UnsetType = msgspec.UNSET
    baseMaterialMultiplier: int | float
    baseTimeMultiplier: int | float
    description: str | msgspec.UnsetType = msgspec.UNSET
    detailsPerCategory: list[
        industryAssemblyLines_IndustryAssemblyLinesDetailsPerCategory
    ]
    detailsPerGroup: list[industryAssemblyLines_IndustryAssemblyLinesDetailsPerGroup]
    detailsPerTypeList: (
        list[industryAssemblyLines_IndustryAssemblyLinesDetailsPerTypeList]
        | msgspec.UnsetType
    ) = msgspec.UNSET
    name: str


class industryInstallationTypes_IndustryInstallationTypesAssemblyLines(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    assemblyLineID: int


class IndustryInstallationTypesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    assemblyLines: list[
        industryInstallationTypes_IndustryInstallationTypesAssemblyLines
    ]
    typeID: int


class industryModifierSources_Activity(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    cost: list[industryModifierSources_Modifier] | msgspec.UnsetType = msgspec.UNSET
    time: list[industryModifierSources_Modifier] | msgspec.UnsetType = msgspec.UNSET


class industryModifierSources_FilteredModifier(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    dogmaAttributeID: int
    filterID: int | msgspec.UnsetType = msgspec.UNSET


class industryModifierSources_ManufacturingActivity(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    cost: list[industryModifierSources_Modifier] | msgspec.UnsetType = msgspec.UNSET
    material: list[industryModifierSources_FilteredModifier] | msgspec.UnsetType = (
        msgspec.UNSET
    )
    time: list[industryModifierSources_FilteredModifier] | msgspec.UnsetType = (
        msgspec.UNSET
    )


class industryModifierSources_Modifier(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    dogmaAttributeID: int


class industryModifierSources_ReactionActivity(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    material: list[industryModifierSources_FilteredModifier]
    time: list[industryModifierSources_FilteredModifier]


class IndustryModifierSourcesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    copying: industryModifierSources_Activity | msgspec.UnsetType = msgspec.UNSET
    invention: industryModifierSources_Activity | msgspec.UnsetType = msgspec.UNSET
    manufacturing: industryModifierSources_ManufacturingActivity | msgspec.UnsetType = (
        msgspec.UNSET
    )
    reaction: industryModifierSources_ReactionActivity | msgspec.UnsetType = (
        msgspec.UNSET
    )
    researchMaterial: industryModifierSources_Activity | msgspec.UnsetType = (
        msgspec.UNSET
    )
    researchTime: industryModifierSources_Activity | msgspec.UnsetType = msgspec.UNSET
    typeID: int


class IndustryTargetFiltersRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    categoryIDs: list[int]
    groupIDs: list[int]
    name: str
    targetFilterID: int


class landmarks_LandmarksPosition(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    x: int | float
    y: int | float
    z: int | float


class LandmarksRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    description: Localized
    iconID: int | msgspec.UnsetType = msgspec.UNSET
    landmarkID: int
    locationID: int | msgspec.UnsetType = msgspec.UNSET
    name: Localized
    position: landmarks_LandmarksPosition


class linkWithShip_LinkWithShipDbuffs(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    dbuffID: int
    value: int | float


class LinkWithShipRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    applyPvpFlag: bool | msgspec.UnsetType = msgspec.UNSET
    canRelink: bool | msgspec.UnsetType = msgspec.UNSET
    characterEnergyCost: int | float | msgspec.UnsetType = msgspec.UNSET
    dbuffPostLinkDuration: int | msgspec.UnsetType = msgspec.UNSET
    dbuffs: list[linkWithShip_LinkWithShipDbuffs] | msgspec.UnsetType = msgspec.UNSET
    generateCynoInhibitor: bool | msgspec.UnsetType = msgspec.UNSET
    keepDbuffDurationOnLinkBreak: bool | msgspec.UnsetType = msgspec.UNSET
    linkDuration: int | msgspec.UnsetType = msgspec.UNSET
    linkEffectGraphicIDOverride: int | msgspec.UnsetType = msgspec.UNSET
    linkableShipTypeListID: int | msgspec.UnsetType = msgspec.UNSET
    maxLinkRange: int | msgspec.UnsetType = msgspec.UNSET
    omegaOnly: bool | msgspec.UnsetType = msgspec.UNSET
    solarsystemInterferenceCost: int | float | msgspec.UnsetType = msgspec.UNSET
    typeID: int


class mapAsteroidBelts_MapAsteroidBeltsPosition(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    x: int | float
    y: int | float
    z: int | float


class mapAsteroidBelts_MapAsteroidBeltsStatistics(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    density: int | float
    eccentricity: int | float
    escapeVelocity: int | float
    locked: bool
    massDust: int | float
    massGas: int | float | msgspec.UnsetType = msgspec.UNSET
    orbitPeriod: int | float
    orbitRadius: int | float
    rotationRate: int | float
    spectralClass: str
    surfaceGravity: int | float
    temperature: int | float


class MapAsteroidBeltsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    asteroidBeltID: int
    celestialIndex: int
    orbitID: int
    orbitIndex: int
    position: mapAsteroidBelts_MapAsteroidBeltsPosition
    radius: int | float | msgspec.UnsetType = msgspec.UNSET
    solarSystemID: int
    statistics: mapAsteroidBelts_MapAsteroidBeltsStatistics | msgspec.UnsetType = (
        msgspec.UNSET
    )
    typeID: int
    uniqueName: Localized | msgspec.UnsetType = msgspec.UNSET


class mapConstellations_MapConstellationsPosition(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    x: int | float
    y: int | float
    z: int | float


class MapConstellationsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    constellationID: int
    factionID: int | msgspec.UnsetType = msgspec.UNSET
    name: Localized
    position: mapConstellations_MapConstellationsPosition
    regionID: int
    solarSystemIDs: list[int]
    wormholeClassID: int | msgspec.UnsetType = msgspec.UNSET


class mapMoons_MapMoonsAttributes(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    heightMap1: int
    heightMap2: int
    shaderPreset: int


class mapMoons_MapMoonsPosition(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    x: int | float
    y: int | float
    z: int | float


class mapMoons_MapMoonsStatistics(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    density: int | float
    eccentricity: int | float
    escapeVelocity: int | float
    locked: bool
    massDust: int | float
    massGas: int | float | msgspec.UnsetType = msgspec.UNSET
    orbitPeriod: int | float
    orbitRadius: int | float
    pressure: int | float
    rotationRate: int | float
    spectralClass: str
    surfaceGravity: int | float
    temperature: int | float


class MapMoonsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    attributes: mapMoons_MapMoonsAttributes
    celestialIndex: int
    moonID: int
    npcStationIDs: list[int] | msgspec.UnsetType = msgspec.UNSET
    orbitID: int
    orbitIndex: int
    position: mapMoons_MapMoonsPosition
    radius: int | float
    solarSystemID: int
    statistics: mapMoons_MapMoonsStatistics | msgspec.UnsetType = msgspec.UNSET
    typeID: int
    uniqueName: Localized | msgspec.UnsetType = msgspec.UNSET


class mapPlanets_MapPlanetsAttributes(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    heightMap1: int
    heightMap2: int
    population: bool
    shaderPreset: int


class mapPlanets_MapPlanetsPosition(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    x: int | float
    y: int | float
    z: int | float


class mapPlanets_MapPlanetsStatistics(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    density: int | float
    eccentricity: int | float
    escapeVelocity: int | float
    locked: bool
    massDust: int | float
    massGas: int | float | msgspec.UnsetType = msgspec.UNSET
    orbitPeriod: int | float | msgspec.UnsetType = msgspec.UNSET
    orbitRadius: int | float | msgspec.UnsetType = msgspec.UNSET
    pressure: int | float
    rotationRate: int | float
    spectralClass: str
    surfaceGravity: int | float | msgspec.UnsetType = msgspec.UNSET
    temperature: int | float


class MapPlanetsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    asteroidBeltIDs: list[int] | msgspec.UnsetType = msgspec.UNSET
    attributes: mapPlanets_MapPlanetsAttributes
    celestialIndex: int
    moonIDs: list[int] | msgspec.UnsetType = msgspec.UNSET
    npcStationIDs: list[int] | msgspec.UnsetType = msgspec.UNSET
    orbitID: int
    planetID: int
    position: mapPlanets_MapPlanetsPosition
    radius: int
    solarSystemID: int
    statistics: mapPlanets_MapPlanetsStatistics
    typeID: int
    uniqueName: Localized | msgspec.UnsetType = msgspec.UNSET


class mapRegions_MapRegionsPosition(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    x: int | float
    y: int | float
    z: int | float


class MapRegionsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    constellationIDs: list[int]
    description: Localized | msgspec.UnsetType = msgspec.UNSET
    factionID: int | msgspec.UnsetType = msgspec.UNSET
    name: Localized
    nebulaID: int
    position: mapRegions_MapRegionsPosition
    regionID: int
    wormholeClassID: int | msgspec.UnsetType = msgspec.UNSET


class mapSecondarySuns_MapSecondarySunsPosition(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    x: int | float
    y: int | float
    z: int | float


class MapSecondarySunsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    effectBeaconTypeID: int
    position: mapSecondarySuns_MapSecondarySunsPosition
    solarSystemID: int
    sunID: int
    typeID: int


class mapSolarSystems_MapSolarSystemsPosition(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    x: int | float
    y: int | float
    z: int | float


class mapSolarSystems_MapSolarSystemsPosition2D(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    x: int | float
    y: int | float


class MapSolarSystemsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    border: bool | msgspec.UnsetType = msgspec.UNSET
    constellationID: int
    corridor: bool | msgspec.UnsetType = msgspec.UNSET
    disallowedAnchorCategories: list[int] | msgspec.UnsetType = msgspec.UNSET
    disallowedAnchorGroups: list[int] | msgspec.UnsetType = msgspec.UNSET
    factionID: int | msgspec.UnsetType = msgspec.UNSET
    fringe: bool | msgspec.UnsetType = msgspec.UNSET
    hub: bool | msgspec.UnsetType = msgspec.UNSET
    international: bool | msgspec.UnsetType = msgspec.UNSET
    luminosity: int | float | msgspec.UnsetType = msgspec.UNSET
    name: Localized
    planetIDs: list[int]
    position: mapSolarSystems_MapSolarSystemsPosition
    position2D: mapSolarSystems_MapSolarSystemsPosition2D | msgspec.UnsetType = (
        msgspec.UNSET
    )
    radius: int | float
    regionID: int
    regional: bool | msgspec.UnsetType = msgspec.UNSET
    securityClass: str | msgspec.UnsetType = msgspec.UNSET
    securityStatus: int | float
    solarSystemID: int
    starID: int | msgspec.UnsetType = msgspec.UNSET
    stargateIDs: list[int]
    visualEffect: str | msgspec.UnsetType = msgspec.UNSET
    wormholeClassID: int | msgspec.UnsetType = msgspec.UNSET


class mapStargates_MapStargatesDestination(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    solarSystemID: int
    stargateID: int


class mapStargates_MapStargatesPosition(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    x: int | float
    y: int | float
    z: int | float


class MapStargatesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    destination: mapStargates_MapStargatesDestination
    position: mapStargates_MapStargatesPosition
    solarSystemID: int
    stargateID: int
    typeID: int


class mapStars_MapStarsStatistics(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    age: int | float
    life: int | float
    luminosity: int | float
    spectralClass: str
    temperature: int | float


class MapStarsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    radius: int
    solarSystemID: int
    starID: int
    statistics: mapStars_MapStarsStatistics | msgspec.UnsetType = msgspec.UNSET
    typeID: int


class MarketGroupsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    description: Localized | msgspec.UnsetType = msgspec.UNSET
    hasTypes: bool
    iconID: int | msgspec.UnsetType = msgspec.UNSET
    marketGroupID: int
    name: Localized
    parentGroupID: int | msgspec.UnsetType = msgspec.UNSET


class masteries_MasteriesLevels(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    certificateIDs: list[int]
    level: int


class MasteriesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    levels: list[masteries_MasteriesLevels]
    typeID: int


class MercenaryTacticalOperationsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    anarchyImpact: int
    description: Localized
    developmentImpact: int
    dungeonID: int
    infomorphBonus: int
    name: Localized


class metaGroups_MetaGroupsColor(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    b: int | float
    g: int | float
    r: int | float


class MetaGroupsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    color: metaGroups_MetaGroupsColor | msgspec.UnsetType = msgspec.UNSET
    description: Localized | msgspec.UnsetType = msgspec.UNSET
    iconID: int | msgspec.UnsetType = msgspec.UNSET
    iconSuffix: str | msgspec.UnsetType = msgspec.UNSET
    metaGroupID: int
    name: Localized


class MetenoxMoonDrillRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    miningCycleTime: int | msgspec.UnsetType = msgspec.UNSET
    miningEfficiency: int | float | msgspec.UnsetType = msgspec.UNSET
    reagentsConsumedPerCycle: int | msgspec.UnsetType = msgspec.UNSET
    typeID: int


class militaryCampaignObjectives_Annotations(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    requiredEnlistmentWithFactionID: int | msgspec.UnsetType = msgspec.UNSET
    restrictionTooltip: Localized | msgspec.UnsetType = msgspec.UNSET
    warning1: Localized | msgspec.UnsetType = msgspec.UNSET
    warning2: Localized | msgspec.UnsetType = msgspec.UNSET
    warning3: Localized | msgspec.UnsetType = msgspec.UNSET
    warning4: Localized | msgspec.UnsetType = msgspec.UNSET
    warning5: Localized | msgspec.UnsetType = msgspec.UNSET
    warning6: Localized | msgspec.UnsetType = msgspec.UNSET


class militaryCampaignObjectives_Configuration(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    name: str
    parameters: list[militaryCampaignObjectives_Parameter]


class militaryCampaignObjectives_Matcher(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    values: list[militaryCampaignObjectives_MatcherValues]


class militaryCampaignObjectives_MatcherValues(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    valueType: str
    values: list[str] | msgspec.UnsetType = msgspec.UNSET


class militaryCampaignObjectives_Parameter(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    key: str
    matcher: militaryCampaignObjectives_Matcher | msgspec.UnsetType = msgspec.UNSET


class militaryCampaignObjectives_Reward(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    amountPerInterval: int
    issuer: Issuer
    progressInterval: int


class militaryCampaignObjectives_Rewards(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    isk: militaryCampaignObjectives_Reward | msgspec.UnsetType = msgspec.UNSET
    lp: militaryCampaignObjectives_Reward | msgspec.UnsetType = msgspec.UNSET
    standing: militaryCampaignObjectives_Standing | msgspec.UnsetType = msgspec.UNSET


class militaryCampaignObjectives_Standing(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    gainPercentPerInterval: int | float
    issuer: Issuer
    progressInterval: int


class MilitaryCampaignObjectivesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    annotations: militaryCampaignObjectives_Annotations
    campaignID: str
    careerPath: str
    contentTags: list[str]
    contributionMethodConfiguration: militaryCampaignObjectives_Configuration
    issuer: Issuer
    maxProgressPerParticipant: int
    objectiveID: str
    presentingCharacterID: int
    rewards: militaryCampaignObjectives_Rewards
    subtitle: Localized
    targetProgress: int
    title: Localized


class militaryCampaigns_Annotations(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    achievementUUID: str | msgspec.UnsetType = msgspec.UNSET
    aoCampaignCardButtonImage: str | msgspec.UnsetType = msgspec.UNSET
    backgroundVideoLoop: str | msgspec.UnsetType = msgspec.UNSET
    briefingBackground: str | msgspec.UnsetType = msgspec.UNSET
    briefingFailureDescription: Localized | msgspec.UnsetType = msgspec.UNSET
    briefingFailureHeader: Localized | msgspec.UnsetType = msgspec.UNSET
    briefingFinalWords: Localized | msgspec.UnsetType = msgspec.UNSET
    briefingForeground: str | msgspec.UnsetType = msgspec.UNSET
    briefingGoalDescription: Localized | msgspec.UnsetType = msgspec.UNSET
    briefingHeader: Localized | msgspec.UnsetType = msgspec.UNSET
    briefingMiddleground: str | msgspec.UnsetType = msgspec.UNSET
    briefingSuccessDescription: Localized | msgspec.UnsetType = msgspec.UNSET
    briefingSuccessHeader: Localized | msgspec.UnsetType = msgspec.UNSET
    campaignSet: str | msgspec.UnsetType = msgspec.UNSET
    dashboardAmbientBackground: str | msgspec.UnsetType = msgspec.UNSET
    dashboardBackground: str | msgspec.UnsetType = msgspec.UNSET
    dashboardForeground: str | msgspec.UnsetType = msgspec.UNSET
    dashboardMiddleground: str | msgspec.UnsetType = msgspec.UNSET
    finishedCampaignEnded: Localized | msgspec.UnsetType = msgspec.UNSET
    finishedFailureDescription: Localized | msgspec.UnsetType = msgspec.UNSET
    finishedResolutionStateFailure: Localized | msgspec.UnsetType = msgspec.UNSET
    finishedResolutionStateSuccess: Localized | msgspec.UnsetType = msgspec.UNSET
    finishedSuccessDescription: Localized | msgspec.UnsetType = msgspec.UNSET
    foregroundVideoIntro: str | msgspec.UnsetType = msgspec.UNSET
    foregroundVideoLoop: str | msgspec.UnsetType = msgspec.UNSET
    foregroundVideoOutro: str | msgspec.UnsetType = msgspec.UNSET
    infoLabel: Localized | msgspec.UnsetType = msgspec.UNSET
    infoLabelHint: Localized | msgspec.UnsetType = msgspec.UNSET
    mapFocusEntityID: int | msgspec.UnsetType = msgspec.UNSET
    mapHeader: Localized | msgspec.UnsetType = msgspec.UNSET
    mapSection1Paragraph: Localized | msgspec.UnsetType = msgspec.UNSET
    mapSection1Title: Localized | msgspec.UnsetType = msgspec.UNSET
    mapSection2Paragraph: Localized | msgspec.UnsetType = msgspec.UNSET
    mapSection2Title: Localized | msgspec.UnsetType = msgspec.UNSET
    mapSection3Paragraph: Localized | msgspec.UnsetType = msgspec.UNSET
    mapSection3Title: Localized | msgspec.UnsetType = msgspec.UNSET
    mapSubheader: Localized | msgspec.UnsetType = msgspec.UNSET
    mapTitle: Localized | msgspec.UnsetType = msgspec.UNSET
    middlegroundVideoIntro: str | msgspec.UnsetType = msgspec.UNSET
    middlegroundVideoLoop: str | msgspec.UnsetType = msgspec.UNSET
    middlegroundVideoOutro: str | msgspec.UnsetType = msgspec.UNSET
    presentingCharacterName: Localized | msgspec.UnsetType = msgspec.UNSET
    presentingCharacterSubtitle: Localized | msgspec.UnsetType = msgspec.UNSET
    presentingCharacterTexturePath: str | msgspec.UnsetType = msgspec.UNSET
    race: str | msgspec.UnsetType = msgspec.UNSET
    themePack: str | msgspec.UnsetType = msgspec.UNSET
    towCampaignCardButtonImage: str | msgspec.UnsetType = msgspec.UNSET
    uiIndex: int | msgspec.UnsetType = msgspec.UNSET


class MilitaryCampaignsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    annotations: militaryCampaigns_Annotations
    campaignID: str
    issuer: Issuer
    subtitle: Localized
    targetProgress: int
    title: Localized


class missions_MissionsCourierMission(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    objectiveQuantity: int | msgspec.UnsetType = msgspec.UNSET
    objectiveSingleton: bool | msgspec.UnsetType = msgspec.UNSET
    objectiveTypeID: int


class missions_MissionsExtraStandings(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    factionID: int
    standing: int | float


class missions_MissionsKillMission(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    dropItemInMissionContainer: int | msgspec.UnsetType = msgspec.UNSET
    dungeonID: int | msgspec.UnsetType = msgspec.UNSET
    objectiveQuantity: int | msgspec.UnsetType = msgspec.UNSET
    objectiveTypeID: int | msgspec.UnsetType = msgspec.UNSET


class missions_MissionsMessages(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    kind: missions_MissionsMessages_Kind
    text: Localized


class missions_MissionsMissionRewards(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    bonusReward: missions_MissionsMissionRewardsBonusReward | msgspec.UnsetType = (
        msgspec.UNSET
    )
    bonusTimeInterval: int | msgspec.UnsetType = msgspec.UNSET
    reward: missions_MissionsMissionRewardsReward | msgspec.UnsetType = msgspec.UNSET


class missions_MissionsMissionRewardsBonusReward(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    rewardQuantity: int | msgspec.UnsetType = msgspec.UNSET
    rewardTypeID: int | msgspec.UnsetType = msgspec.UNSET


class missions_MissionsMissionRewardsReward(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    rewardQuantity: int | msgspec.UnsetType = msgspec.UNSET
    rewardTypeID: int | msgspec.UnsetType = msgspec.UNSET


class MissionsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    agentTypeID: int | msgspec.UnsetType = msgspec.UNSET
    corporationID: int | msgspec.UnsetType = msgspec.UNSET
    courierMission: missions_MissionsCourierMission | msgspec.UnsetType = msgspec.UNSET
    expirationTime: int | msgspec.UnsetType = msgspec.UNSET
    extraStandings: list[missions_MissionsExtraStandings] | msgspec.UnsetType = (
        msgspec.UNSET
    )
    factionID: int | msgspec.UnsetType = msgspec.UNSET
    hasStandingRewards: bool | msgspec.UnsetType = msgspec.UNSET
    initialAgentGiftQuantity: int | msgspec.UnsetType = msgspec.UNSET
    initialAgentGiftTypeID: int | msgspec.UnsetType = msgspec.UNSET
    killMission: missions_MissionsKillMission | msgspec.UnsetType = msgspec.UNSET
    messages: list[missions_MissionsMessages] | msgspec.UnsetType = msgspec.UNSET
    missionID: int
    missionRewards: missions_MissionsMissionRewards | msgspec.UnsetType = msgspec.UNSET
    name: Localized


class NotificationTypesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    displayName: Localized | msgspec.UnsetType = msgspec.UNSET
    internalName: str
    notificationTypeID: int


class npcCharacters_NpcCharactersAgent(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    agentTypeID: int
    divisionID: int
    isLocator: bool
    level: int


class npcCharacters_NpcCharactersSkills(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    typeID: int


class NpcCharactersRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    agent: npcCharacters_NpcCharactersAgent | msgspec.UnsetType = msgspec.UNSET
    ancestryID: int | msgspec.UnsetType = msgspec.UNSET
    bloodlineID: int
    careerID: int | msgspec.UnsetType = msgspec.UNSET
    ceo: bool
    characterID: int
    corporationID: int
    description: str | msgspec.UnsetType = msgspec.UNSET
    gender: bool
    locationID: int | msgspec.UnsetType = msgspec.UNSET
    name: Localized
    raceID: int
    schoolID: int | msgspec.UnsetType = msgspec.UNSET
    skills: list[npcCharacters_NpcCharactersSkills] | msgspec.UnsetType = msgspec.UNSET
    specialityID: int | msgspec.UnsetType = msgspec.UNSET
    startDate: str | msgspec.UnsetType = msgspec.UNSET
    uniqueName: bool


class NpcCorporationDivisionsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    description: Localized | msgspec.UnsetType = msgspec.UNSET
    displayName: str | msgspec.UnsetType = msgspec.UNSET
    divisionID: int
    internalName: str
    leaderTypeName: Localized
    name: Localized


class npcCorporations_NpcCorporationsCorporationTrades(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    typeID: int
    value: int | float


class npcCorporations_NpcCorporationsDivisions(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    divisionID: int
    divisionNumber: int
    leaderID: int
    size: int | msgspec.UnsetType = msgspec.UNSET


class npcCorporations_NpcCorporationsExchangeRates(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    corporationID: int
    rate: int | float


class npcCorporations_NpcCorporationsInvestors(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    corporationID: int
    shares: int


class NpcCorporationsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    allowedMemberRaces: list[int] | msgspec.UnsetType = msgspec.UNSET
    ceoID: int | msgspec.UnsetType = msgspec.UNSET
    corporationID: int
    corporationTrades: (
        list[npcCorporations_NpcCorporationsCorporationTrades] | msgspec.UnsetType
    ) = msgspec.UNSET
    deleted: bool
    description: Localized | msgspec.UnsetType = msgspec.UNSET
    divisions: list[npcCorporations_NpcCorporationsDivisions] | msgspec.UnsetType = (
        msgspec.UNSET
    )
    enemyID: int | msgspec.UnsetType = msgspec.UNSET
    exchangeRates: (
        list[npcCorporations_NpcCorporationsExchangeRates] | msgspec.UnsetType
    ) = msgspec.UNSET
    extent: npcCorporations_Extent
    factionID: int | msgspec.UnsetType = msgspec.UNSET
    friendID: int | msgspec.UnsetType = msgspec.UNSET
    hasPlayerPersonnelManager: bool
    iconID: int | msgspec.UnsetType = msgspec.UNSET
    initialPrice: int
    investors: list[npcCorporations_NpcCorporationsInvestors] | msgspec.UnsetType = (
        msgspec.UNSET
    )
    lpOfferTables: list[int] | msgspec.UnsetType = msgspec.UNSET
    mainActivityID: int | msgspec.UnsetType = msgspec.UNSET
    memberLimit: int
    minSecurity: int | float
    minimumJoinStanding: int
    name: Localized
    raceID: int | msgspec.UnsetType = msgspec.UNSET
    secondaryActivityID: int | msgspec.UnsetType = msgspec.UNSET
    sendCharTerminationMessage: bool
    shares: int
    size: npcCorporations_Size
    sizeFactor: int | float | msgspec.UnsetType = msgspec.UNSET
    solarSystemID: int | msgspec.UnsetType = msgspec.UNSET
    stationID: int | msgspec.UnsetType = msgspec.UNSET
    taxRate: int | float
    tickerName: str
    uniqueName: bool


class npcStations_Position(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    x: int | float
    y: int | float
    z: int | float


class NpcStationsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    celestialIndex: int | msgspec.UnsetType = msgspec.UNSET
    operationID: int
    orbitID: int
    orbitIndex: int | msgspec.UnsetType = msgspec.UNSET
    ownerID: int
    position: npcStations_Position
    reprocessingEfficiency: int | float
    reprocessingHangarFlag: int
    reprocessingStationsTake: int | float
    solarSystemID: int
    stationID: int
    typeID: int
    useOperationName: bool


class planetResources_Reagent(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    amount_per_cycle: int
    cycle_period: int
    secured_capacity: int
    type_id: int
    unsecured_capacity: int


class PlanetResourcesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    celestialID: int
    power: int
    reagent: planetResources_Reagent | msgspec.UnsetType = msgspec.UNSET
    workforce: int | msgspec.UnsetType = msgspec.UNSET


class planetSchematics_PlanetSchematicsTypes(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    isInput: bool
    quantity: int
    typeID: int


class PlanetSchematicsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    cycleTime: int
    name: Localized
    pins: list[int]
    schematicID: int
    types: list[planetSchematics_PlanetSchematicsTypes]


class proximityTrap_ProximityTrapDbuffs(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    dbuffID: int
    value: int | float


class ProximityTrapRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    dbuffDuration: int | msgspec.UnsetType = msgspec.UNSET
    dbuffs: list[proximityTrap_ProximityTrapDbuffs] | msgspec.UnsetType = msgspec.UNSET
    forceDecloakDuration: int | msgspec.UnsetType = msgspec.UNSET
    resetDelay: int | msgspec.UnsetType = msgspec.UNSET
    showPerimeterLights: bool | msgspec.UnsetType = msgspec.UNSET
    triggerDelay: int | msgspec.UnsetType = msgspec.UNSET
    triggerFilterTypeListID: int | msgspec.UnsetType = msgspec.UNSET
    triggerRange: int | msgspec.UnsetType = msgspec.UNSET
    typeID: int


class races_RacesSkills(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    level: int
    typeID: int


class RacesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    description: Localized | msgspec.UnsetType = msgspec.UNSET
    iconID: int | msgspec.UnsetType = msgspec.UNSET
    name: Localized
    raceID: int
    shipTypeID: int | msgspec.UnsetType = msgspec.UNSET
    skills: list[races_RacesSkills] | msgspec.UnsetType = msgspec.UNSET


class SchemaChangelogRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    afterBuildNumber: int
    date: str
    tables: list[_schemaChangelog_ChangedTable]


class SchoolMapRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    schoolID: int
    schoolMapID: int
    solarSystemID: int


class SchoolsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    careerAgents: list[int] | msgspec.UnsetType = msgspec.UNSET
    careerID: int
    characterDescription: Localized | msgspec.UnsetType = msgspec.UNSET
    corporationID: int
    description: Localized | msgspec.UnsetType = msgspec.UNSET
    iconID: int | msgspec.UnsetType = msgspec.UNSET
    isStarterSpaceSchool: bool | msgspec.UnsetType = msgspec.UNSET
    name: Localized
    raceID: int
    schoolID: int
    startingStations: list[int] | msgspec.UnsetType = msgspec.UNSET
    title: Localized | msgspec.UnsetType = msgspec.UNSET


class SdeRecord(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """Generated schema object."""

    buildNumber: int
    key: str
    releaseDate: str


class ShipTreeElementsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    description: Localized
    elementID: int
    icon: str
    name: Localized


class shipTreeFactions_ShipTreeFactionsElements(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    elementID: int
    position: int


class ShipTreeFactionsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    description: Localized
    elements: list[shipTreeFactions_ShipTreeFactionsElements]
    factionID: int
    icon: str


class shipTreeGroups_ShipTreeGroupsElements(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    elementID: int
    position: int


class shipTreeGroups_ShipTreeGroupsPreReqSkills(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    factionID: int
    skills: list[shipTreeGroups_ShipTreeGroupsPreReqSkillsSkills]


class shipTreeGroups_ShipTreeGroupsPreReqSkillsSkills(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    display: bool
    level: int
    skillTypeID: int


class ShipTreeGroupsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    description: Localized | msgspec.UnsetType = msgspec.UNSET
    elements: list[shipTreeGroups_ShipTreeGroupsElements]
    groupID: int
    icon: str
    iconLarge: str
    iconSmall: str
    iconSmallNPC: str
    name: Localized
    preReqSkills: list[shipTreeGroups_ShipTreeGroupsPreReqSkills]


class skillPlans_SkillPlansMilestones(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    level: int | msgspec.UnsetType = msgspec.UNSET
    typeID: int


class skillPlans_SkillPlansSkillRequirements(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    level: int
    typeID: int


class SkillPlansRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    careerPathID: int | msgspec.UnsetType = msgspec.UNSET
    description: Localized | msgspec.UnsetType = msgspec.UNSET
    factionID: int | msgspec.UnsetType = msgspec.UNSET
    internalName: str | msgspec.UnsetType = msgspec.UNSET
    milestones: list[skillPlans_SkillPlansMilestones] | msgspec.UnsetType = (
        msgspec.UNSET
    )
    name: Localized | msgspec.UnsetType = msgspec.UNSET
    npcCorporationDivision: int | msgspec.UnsetType = msgspec.UNSET
    skillPlanID: int
    skillRequirements: list[skillPlans_SkillPlansSkillRequirements]


class SkinLicensesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    duration: int
    isSingleUse: bool | msgspec.UnsetType = msgspec.UNSET
    licenseTypeID: int
    skinID: int


class SkinMaterialsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    displayName: Localized | msgspec.UnsetType = msgspec.UNSET
    materialSetID: int
    skinMaterialID: int


class SkinrComponentCategoriesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    categoryID: int
    name: str


class skinrComponentPointValues_SkinrComponentPointValuesRarities(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    points: int
    rarityID: int


class SkinrComponentPointValuesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    categoryID: int
    rarities: list[skinrComponentPointValues_SkinrComponentPointValuesRarities]


class SkinrComponentRaritiesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    name: Localized
    rank: int
    rarityID: int


class skinrComponents_SkinrComponentsAssociatedTypeIDs(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    licenseUsesGranted: int
    typeID: int


class skinrComponents_SkinrComponentsSequenceBinder(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    count: int
    itemTypeID: int


class SkinrComponentsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    associatedTypeIds: list[skinrComponents_SkinrComponentsAssociatedTypeIDs]
    category: int
    componentID: int
    finish: skinrComponents_Finish
    iconFile: str
    name: Localized
    projectionTypeU: str
    projectionTypeV: str
    published: bool | msgspec.UnsetType = msgspec.UNSET
    rarity: int
    resourceFile: str
    sequenceBinder: skinrComponents_SkinrComponentsSequenceBinder


class SkinrSlotCategoriesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    categoryID: int
    name: str


class SkinrSlotConfigurationsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    allowAllShips: bool | msgspec.UnsetType = msgspec.UNSET
    config: list[int]
    id: int
    name: str
    priority: int
    ships: list[int] | msgspec.UnsetType = msgspec.UNSET


class SkinrSlotNamesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    id: int
    name: str


class SkinrSlotsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    allowedDesignComponentCategories: list[int]
    category: int
    name: Localized
    slotID: int


class skinrSlotsToMaterials_SkinrSlotsToMaterialsSlots(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    materialID: int
    slotID: int


class SkinrSlotsToMaterialsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    factionID: int
    slots: list[skinrSlotsToMaterials_SkinrSlotsToMaterialsSlots]


class skinrTierThresholds_SkinrTierThresholdsTiers(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    level: int
    maxPoints: int


class SkinrTierThresholdsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    infoBubbleGroupID: int
    tiers: list[skinrTierThresholds_SkinrTierThresholdsTiers]


class SkinsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    allowCCPDevs: bool
    internalName: str
    isStructureSkin: bool | msgspec.UnsetType = msgspec.UNSET
    skinID: int
    skinMaterialID: int
    types: list[int]
    visibleSerenity: bool
    visibleTranquility: bool


class sovereigntyUpgrades_SovereigntyUpgradesFuel(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    hourly_upkeep: int
    startup_cost: int
    type_id: int


class SovereigntyUpgradesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    fuel: sovereigntyUpgrades_SovereigntyUpgradesFuel | msgspec.UnsetType = (
        msgspec.UNSET
    )
    mutually_exclusive_group: str
    power_allocation: int
    power_production: int
    typeID: int
    workforce_allocation: int
    workforce_production: int


class stationOperations_StationOperationsStationTypes(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    raceID: int
    typeID: int


class StationOperationsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    activityID: int
    border: int | float
    corridor: int | float
    description: Localized | msgspec.UnsetType = msgspec.UNSET
    fringe: int | float
    hub: int | float
    manufacturingFactor: int | float
    operationID: int
    operationName: Localized
    ratio: int | float
    researchFactor: int | float
    services: list[int]
    stationTypes: (
        list[stationOperations_StationOperationsStationTypes] | msgspec.UnsetType
    ) = msgspec.UNSET


class StationServicesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    description: Localized | msgspec.UnsetType = msgspec.UNSET
    serviceID: int
    serviceName: Localized


class stationStandingsRestrictions_StationStandingsRestrictionsServices(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    serviceID: int
    standing: int | float


class StationStandingsRestrictionsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    id: int
    services: list[stationStandingsRestrictions_StationStandingsRestrictionsServices]


class systemDbuffEmitters_SystemDbuffEmittersDbuffs(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    dbuffCollectionID: int
    value: int | float


class SystemDbuffEmittersRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    dbuffs: list[systemDbuffEmitters_SystemDbuffEmittersDbuffs] | msgspec.UnsetType = (
        msgspec.UNSET
    )
    duration: int | msgspec.UnsetType = msgspec.UNSET
    excludeProtected: bool | msgspec.UnsetType = msgspec.UNSET
    interval: int | msgspec.UnsetType = msgspec.UNSET
    typeID: int


class systemWideEffects_SystemWideEffectsDbuffs(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    dbuffID: int
    value: int | float


class SystemWideEffectsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    dbuffs: list[systemWideEffects_SystemWideEffectsDbuffs] | msgspec.UnsetType = (
        msgspec.UNSET
    )
    eligibleTypeListID: int | msgspec.UnsetType = msgspec.UNSET
    environmentTypeID: int | msgspec.UnsetType = msgspec.UNSET
    typeID: int


class TranslationLanguagesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    language: str
    name: str


class typeBonus_Bonus(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    bonus: int | float | msgspec.UnsetType = msgspec.UNSET
    bonusText: Localized
    importance: int
    unitID: int | msgspec.UnsetType = msgspec.UNSET


class typeBonus_TypeBonusMiscBonuses(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    bonus: int | float | msgspec.UnsetType = msgspec.UNSET
    bonusText: Localized
    importance: int
    isPositive: bool | msgspec.UnsetType = msgspec.UNSET
    unitID: int | msgspec.UnsetType = msgspec.UNSET


class typeBonus_TypeBonusTypes(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    bonuses: list[typeBonus_Bonus]
    typeID: int


class TypeBonusRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    iconID: int | msgspec.UnsetType = msgspec.UNSET
    miscBonuses: list[typeBonus_TypeBonusMiscBonuses] | msgspec.UnsetType = (
        msgspec.UNSET
    )
    roleBonuses: list[typeBonus_Bonus] | msgspec.UnsetType = msgspec.UNSET
    typeID: int
    types: list[typeBonus_TypeBonusTypes] | msgspec.UnsetType = msgspec.UNSET


class typeDogma_TypeDogmaDogmaAttributes(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    attributeID: int
    value: int | float


class typeDogma_TypeDogmaDogmaEffects(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    effectID: int
    isDefault: bool


class TypeDogmaRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    dogmaAttributes: list[typeDogma_TypeDogmaDogmaAttributes]
    dogmaEffects: list[typeDogma_TypeDogmaDogmaEffects]
    typeID: int


class typeElements_TypeElementsElements(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    elementID: int
    position: int


class TypeElementsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    elements: list[typeElements_TypeElementsElements]
    typeID: int


class TypeListsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    displayDescription: Localized | msgspec.UnsetType = msgspec.UNSET
    displayName: Localized | msgspec.UnsetType = msgspec.UNSET
    excludedCategoryIDs: list[int]
    excludedGroupIDs: list[int]
    excludedTypeIDs: list[int]
    includedCategoryIDs: list[int]
    includedGroupIDs: list[int]
    includedTypeIDs: list[int]
    name: str
    typeListID: int


class typeMaterials_TypeMaterialsMaterials(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    materialTypeID: int
    quantity: int


class typeMaterials_TypeMaterialsRandomizedMaterials(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    materialTypeID: int
    quantityMax: int
    quantityMin: int


class TypeMaterialsRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    materials: list[typeMaterials_TypeMaterialsMaterials]
    randomizedMaterials: (
        list[typeMaterials_TypeMaterialsRandomizedMaterials] | msgspec.UnsetType
    ) = msgspec.UNSET
    typeID: int


class TypesRecord(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Generated schema object."""

    basePrice: int | float | msgspec.UnsetType = msgspec.UNSET
    capacity: int | float | msgspec.UnsetType = msgspec.UNSET
    description: Localized | msgspec.UnsetType = msgspec.UNSET
    factionID: int | msgspec.UnsetType = msgspec.UNSET
    graphicID: int | msgspec.UnsetType = msgspec.UNSET
    groupID: int
    iconID: int | msgspec.UnsetType = msgspec.UNSET
    isDynamicType: bool | msgspec.UnsetType = msgspec.UNSET
    isRepackable: bool | msgspec.UnsetType = msgspec.UNSET
    marketGroupID: int | msgspec.UnsetType = msgspec.UNSET
    mass: int | float | msgspec.UnsetType = msgspec.UNSET
    metaGroupID: int | msgspec.UnsetType = msgspec.UNSET
    metaLevel: int | msgspec.UnsetType = msgspec.UNSET
    name: Localized
    packagedVolume: int | float | msgspec.UnsetType = msgspec.UNSET
    portionSize: int | msgspec.UnsetType = msgspec.UNSET
    published: bool | msgspec.UnsetType = msgspec.UNSET
    raceID: int | msgspec.UnsetType = msgspec.UNSET
    radius: int | float | msgspec.UnsetType = msgspec.UNSET
    shipTreeGroupID: int | msgspec.UnsetType = msgspec.UNSET
    soundID: int | msgspec.UnsetType = msgspec.UNSET
    techLevel: int | msgspec.UnsetType = msgspec.UNSET
    typeID: int
    variationParentTypeID: int | msgspec.UnsetType = msgspec.UNSET
    volume: int | float | msgspec.UnsetType = msgspec.UNSET


# Enums and literal aliases


class dogmaAttributes_DataType(IntEnum):
    """Named upstream enum values."""

    instanceBoolean = 0
    instanceInteger = 1
    instanceFloat = 2
    typeBoolean = 3
    typeInteger = 4
    typeFloat = 5
    instanceFloatCharge = 6
    typeHex = 7
    typeDamage = 8
    typeMirror = 9
    typeAttributeId = 10
    typeTypeId = 11
    typeGroupId = 12
    typeTypeListId = 13


class dogmaEffects_Distribution(IntEnum):
    """Named upstream enum values."""

    local = 0
    twosome = 1
    bubble = 2
    systemWide = 3


class dogmaEffects_DogmaEffectsModifierInfo_Operation(IntEnum):
    """Named upstream enum values."""

    preAssignment = -1
    preMul = 0
    preDiv = 1
    modAdd = 2
    modSub = 3
    postMul = 4
    postDiv = 5
    postPercent = 6
    postAssignment = 7
    specialSkillOp = 9


class dogmaEffects_EffectCategoryID(IntEnum):
    """Named upstream enum values."""

    passive = 0
    activation = 1
    target = 2
    area = 3
    online = 4
    overload = 5
    dungeon = 6
    system = 7


dogmaEffects_DogmaEffectsModifierInfo_Domain = Literal[
    "shipID",
    "charID",
    "targetID",
    "otherID",
    "structureID",
    "itemID",
    "target",
]


dogmaEffects_DogmaEffectsModifierInfo_Func = Literal[
    "ItemModifier",
    "LocationRequiredSkillModifier",
    "OwnerRequiredSkillModifier",
    "LocationModifier",
    "LocationGroupModifier",
    "EffectStopper",
]


missions_MissionsMessages_Kind = Literal[
    "messages.mission.failed.agentsays",
    "messages.mission.decline.charsays",
    "messages.mission.briefing",
    "messages.mission.extrainfo.body",
    "messages.mission.completed.nextmission.agentsays",
    "messages.mission.timeout.emailheader",
    "messages.mission.completed.agentsays",
    "messages.mission.declined.agentsays",
    "messages.mission.timeout.emailbody",
    "messages.mission.extrainfo.header",
    "messages.mission.offered.agentsays",
    "messages.mission.quitted.agentsays",
    "messages.mission.complete.charsays",
    "messages.mission.option2.chyarsays",
    "messages.mission.accept.charsays",
    "messages.root.agentsays",
    "messages.mission.accepted.agentsays",
    "messages.mission.offerexpired.email.body",
    "messages.mission.quit.charsays",
    "messages.mission.ask.charsays",
    "messages.mission.offerexpired.email.header",
    "messages.epicMission.journalText.chapterTitle",
    "messages.epicMission.journalText.completedMessage",
    "messages.epicMission.journalText.inProgressMessage",
    "messages.root.missioninprogress.agentsays",
    "messages.mission.option1.charsays",
    "messages.mission.option2.charsays",
    "messages.mission.option3.charsays",
    "messages.mission.option4.charsays",
]


npcCorporations_Extent = Literal[
    "C",
    "G",
    "L",
    "N",
    "R",
]


npcCorporations_Size = Literal[
    "H",
    "L",
    "M",
    "S",
    "T",
]


skinrComponents_Finish = Literal[
    "Matte",
    "Gloss",
    "Satin",
]


# Dataset key aliases


ChangesRecordKey = str

SchemaChangelogRecordKey = int

SdeRecordKey = str

AccountingEntryTypesRecordKey = int

AgentTypesRecordKey = int

AgentsInSpaceRecordKey = int

AncestriesRecordKey = int

AppliedProximityEffectsRecordKey = int

ArchetypesRecordKey = int

BloodlinesRecordKey = int

BlueprintsRecordKey = int

CategoriesRecordKey = int

CertificatesRecordKey = int

CharacterAttributesRecordKey = int

CharacterTitlesRecordKey = str

CloneGradesRecordKey = int

CompressibleTypesRecordKey = int

ContrabandTypesRecordKey = int

ControlTowerResourcesRecordKey = int

CorporationActivitiesRecordKey = int

CorporationRoleGroupsRecordKey = int

CorporationRolesRecordKey = int

DbuffCollectionsRecordKey = int

DogmaAttributeCategoriesRecordKey = int

DogmaAttributesRecordKey = int

DogmaEffectsRecordKey = int

DogmaUnitsRecordKey = int

DungeonsRecordKey = int

DynamicItemAttributesRecordKey = int

EpicArcsRecordKey = int

ExpertSystemsRecordKey = int

FactionsRecordKey = int

FighterAbilitiesRecordKey = int

FighterAbilitiesByTypeRecordKey = int

FreelanceJobSchemasRecordKey = int

GraphicMaterialSetsRecordKey = int

GraphicsRecordKey = int

GroupsRecordKey = int

IconsRecordKey = int

IndustryActivitiesRecordKey = int

IndustryAssemblyLinesRecordKey = int

IndustryInstallationTypesRecordKey = int

IndustryModifierSourcesRecordKey = int

IndustryTargetFiltersRecordKey = int

LandmarksRecordKey = int

LinkWithShipRecordKey = int

MapAsteroidBeltsRecordKey = int

MapConstellationsRecordKey = int

MapMoonsRecordKey = int

MapPlanetsRecordKey = int

MapRegionsRecordKey = int

MapSecondarySunsRecordKey = int

MapSolarSystemsRecordKey = int

MapStargatesRecordKey = int

MapStarsRecordKey = int

MarketGroupsRecordKey = int

MasteriesRecordKey = int

MercenaryTacticalOperationsRecordKey = int

MetaGroupsRecordKey = int

MetenoxMoonDrillRecordKey = int

MilitaryCampaignObjectivesRecordKey = str

MilitaryCampaignsRecordKey = str

MissionsRecordKey = int

NotificationTypesRecordKey = int

NpcCharactersRecordKey = int

NpcCorporationDivisionsRecordKey = int

NpcCorporationsRecordKey = int

NpcStationsRecordKey = int

PlanetResourcesRecordKey = int

PlanetSchematicsRecordKey = int

ProximityTrapRecordKey = int

RacesRecordKey = int

SchoolMapRecordKey = int

SchoolsRecordKey = int

ShipTreeElementsRecordKey = int

ShipTreeFactionsRecordKey = int

ShipTreeGroupsRecordKey = int

SkillPlansRecordKey = int

SkinLicensesRecordKey = int

SkinMaterialsRecordKey = int

SkinrComponentCategoriesRecordKey = int

SkinrComponentPointValuesRecordKey = int

SkinrComponentRaritiesRecordKey = int

SkinrComponentsRecordKey = int

SkinrSlotCategoriesRecordKey = int

SkinrSlotConfigurationsRecordKey = int

SkinrSlotNamesRecordKey = int

SkinrSlotsRecordKey = int

SkinrSlotsToMaterialsRecordKey = int

SkinrTierThresholdsRecordKey = int

SkinsRecordKey = int

SovereigntyUpgradesRecordKey = int

StationOperationsRecordKey = int

StationServicesRecordKey = int

StationStandingsRestrictionsRecordKey = int

SystemDbuffEmittersRecordKey = int

SystemWideEffectsRecordKey = int

TranslationLanguagesRecordKey = str

TypeBonusRecordKey = int

TypeDogmaRecordKey = int

TypeElementsRecordKey = int

TypeListsRecordKey = int

TypeMaterialsRecordKey = int

TypesRecordKey = int
