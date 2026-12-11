from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
DLL = ROOT / "third_party/beyond-the-sword-sdk/CvGameCoreDLL"


def test_occupation_discount_only_wraps_new_conquest_duration():
    source = (DLL / "CvPlayer.cpp").read_text()
    start = source.index("if (bTrade)\n\t{\n\t\tif (isHuman()")
    end = source.index("pCityPlot->setRevealed", start)
    block = source[start:end]
    trade, conquest = block.split("if (bConquest)", 1)
    assert "changeOccupationTimer(iOccupationTimer)" in trade
    assert "conquestOccupationTurns" not in trade
    assert conquest.count("ExpansionRules::conquestOccupationTurns") == 1
    assert source.count("ExpansionRules::conquestOccupationTurns") == 1


def test_research_access_is_additive_once_and_uses_live_team_state():
    source = (DLL / "CvPlayer.cpp").read_text()
    start = source.index("int CvPlayer::getOpenBordersKnownTechResearchModifier")
    end = source.index("int CvPlayer::calculateBaseNetResearch", start)
    block = source[start:end]
    assert "if (eTech == NO_TECH)" in block
    assert "if (ePartner == getTeam())" in block
    assert "kPartner.isVassal(getTeam())" in block
    assert "kTeam.isVassal(ePartner)" in block
    assert "return iBonus;" in block
    assert block.count("iModifier += getOpenBordersKnownTechResearchModifier(eTech);") == 1
    assert "TECH_COST_TOTAL_KNOWN_TEAM_MODIFIER" in block
    assert "TECH_COST_KNOWN_PREREQ_MODIFIER" in block


def test_trait_extensions_are_neutral_and_do_not_introduce_cache_or_save_state():
    source = (DLL / "CvInfos.cpp").read_text()
    for field in ("OpenBordersKnownTechResearchModifier", "ConquestOccupationReductionPercent",
                  "CoastalForeignRouteGold", "CoastalForeignRouteGoldCap",
                  "VeteranGarrisonCulture", "VeteranGarrisonHappiness",
                  "VeteranGarrisonProductionModifier", "VeteranGarrisonMinLevel",
                  "WorkedPlotResearch", "ConditionalImprovementBonusFood",
                  "ConditionalImprovementBonusProduction", "ConditionalImprovementBonusCommerce"):
        assert f'm_i{field}(0)' in source
        assert f'&m_i{field}, "i{field}", 0' in source
    loader = (DLL / "CvXMLLoadUtilitySet.cpp").read_text()
    line = next(line for line in loader.splitlines() if "LoadGlobalClassInfo(GC.getTraitInfo()" in line)
    assert line.rstrip().endswith("false);"), "Trait XML currently has no info-cache serialization"
    assert not re.search(r"CvTraitInfo::(?:read|write)\(FDataStream", source)


def test_coastal_gold_counts_real_routes_before_modifiers_and_refreshes_equal_yields():
    source = (DLL / "CvCity.cpp").read_text()
    start = source.index("int CvCity::getForeignTradeRouteCount")
    end = source.index("void CvCity::clearOrderQueue", start)
    block = source[start:end]
    assert "CvCity* pPartner = getTradeCity(iRoute);" in block
    assert "GET_PLAYER(pPartner->getOwnerINLINE()).isAlive()" in block
    assert "pPartner->getTeam() != getTeam()" in block
    assert "++iRoutes;" in block
    assert "distinctForeignTeams" not in block
    assert "isCoastal(GC.getMIN_WATER_SIZE_FOR_OCEAN())" in block
    assert "ExpansionRules::cappedContribution" in block
    clear, refresh = block.split("void CvCity::updateTradeRoutes()", 1)
    assert clear.index("m_paTradeCities[iI].reset()") < clear.index("updateCommerce(COMMERCE_GOLD)")
    assert refresh.index("setTradeYield(") < refresh.index("updateCommerce(COMMERCE_GOLD)")
    base = source[source.index("int CvCity::getBaseCommerceRateTimes100"):
                  source.index("int CvCity::getTotalCommerceRateModifier")]
    assert "if (eIndex == COMMERCE_GOLD)" in base
    assert "iBaseCommerceRate += 100 * getCoastalForeignTradeGold();" in base
    assert "m_iCoastalForeign" not in (DLL / "CvCity.h").read_text()


def test_trade_gold_help_and_diplomacy_ai_use_the_authoritative_calculation():
    help_source = (DLL / "CvGameTextMgr.cpp").read_text()
    assert 'TXT_KEY_TRAIT_EXP_COASTAL_TRADE' in help_source
    assert 'TXT_KEY_CITY_EXP_COASTAL_TRADE' in help_source
    assert "city.getForeignTradeRouteCount(), city.getCoastalForeignTradeGoldCap()" in help_source
    ai = (DLL / "CvTeamAI.cpp").read_text()
    assert "pCity->getCoastalForeignTradeGold(ePartnerTeam) - pCity->getCoastalForeignTradeGold()" in ai


def test_open_borders_value_counts_both_teams_coastal_gold():
    ai = (DLL / "CvTeamAI.cpp").read_text()
    body = function(ai, "int CvTeamAI::AI_openBordersTradeVal(TeamTypes eTeam) const")
    assert "openBordersMarginalCoastalGold(getID(), eTeam)" in body
    assert "openBordersMarginalCoastalGold(eTeam, getID())" in body


def function(source, signature):
    start = source.index(signature)
    body = source.index("{", start)
    depth = 1
    end = body + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


def test_worked_rules_require_owned_assigned_worked_plots_and_active_prerequisites():
    source = (DLL / "CvCity.cpp").read_text()
    active = function(source, "bool CvCity::isWorkedPlotRuleActive")
    assert "!hasTrait(eTrait)" in active
    assert "isHasTech(kTrait.getWorkedPlotPrereqTech())" in active
    assert "getNumActiveBuilding(eRequired)" in active
    assert "isObsoleteBuilding(eRequired)" in active
    qualifies = function(source, "bool CvCity::qualifiesWorkedPlot")
    for term in ("pPlot->getOwnerINLINE() == getOwnerINLINE()", "pPlot->getWorkingCity() == this",
                 "bWorked, pPlot->isCity(), pPlot->isWater()", 'getDefineINT("RUINS_IMPROVEMENT")',
                 "isWorkedPlotExcludedImprovement", "isFeatureRemove(eFeature)", "kBuild.getRoute()"):
        assert term in qualifies
    count = function(source, "int CvCity::getWorkedPlotCount")
    assert "pPlot != pExclude" in count
    assert "isWorkingPlot(i)" in count
    marginal = function(source, "ExpansionRules::WorkedPlotBonuses CvCity::getWorkedPlotMarginal")
    assert "getWorkedPlotCount(eTrait, pPlot)" in marginal
    assert "bRemove && !isWorkingPlot(pPlot)" in marginal
    assert marginal.count("ExpansionRules::cappedMarginal") == 4


def test_worked_production_is_derived_and_reconstructed_without_new_saved_state():
    source = (DLL / "CvCity.cpp").read_text()
    assert "getWorkedPlotProduction()" in function(source, "int CvCity::getBaseYieldRate")
    setter = function(source, "void CvCity::setBaseYieldRate")
    assert "getWorkedPlotProduction()" in setter and "iNewValue - iDerivedValue" in setter
    update = function(source, "void CvCity::updateImprovementCityCommerceFromTraitsAndCivics")
    assert "m_iWorkedPlotProduction = bonus.production" in update
    assert "invalidateYieldRankCache(YIELD_PRODUCTION)" in update
    assert "bonus.gold" in update and "bonus.research" in update and "bonus.culture" in update
    assert "AI_setAssignWorkDirty" not in update, "Assignment refresh must not dirty assignment recursively"
    assert "updateImprovementCityCommerceFromTraitsAndCivics(false)" in function(source, "void CvCity::read")
    assert "m_iWorkedPlotProduction" not in function(source, "void CvCity::write")
    game = function((DLL / "CvGame.cpp").read_text(), "void CvGame::setFinalInitialized")
    assert game.index("updatePlotGroups()") < game.index("updateImprovementCityCommerceFromTraitsAndCivics")


def test_worked_rules_refresh_without_recomputing_on_every_yield_update():
    city = (DLL / "CvCity.cpp").read_text()
    for signature in ("void CvCity::processBuilding", "void CvCity::setWorkingPlot(int"):
        assert "updateImprovementCityCommerceFromTraitsAndCivics" in function(city, signature)
    plot_source = (DLL / "CvPlot.cpp").read_text()
    plot = function(plot_source, "void CvPlot::updateYield()")
    assert "updateImprovementCityCommerceFromTraitsAndCivics" not in plot
    refresh = function(plot_source, "void CvPlot::refreshWorkedPlotCity()")
    assert "pWorkingCity->updateImprovementCityCommerceFromTraitsAndCivics(true)" in refresh
    assert "pWorkingCity->AI_setAssignWorkDirty(true)" in refresh
    for signature in (
        "void CvPlot::setNOfRiver", "void CvPlot::setWOfRiver",
        "void CvPlot::setPlotType", "void CvPlot::setTerrainType",
        "void CvPlot::setFeatureType", "void CvPlot::setRouteType",
        "void CvPlot::setPlotCity", "void CvPlot::updateWorkingCity",
    ):
        assert "refreshWorkedPlotCity()" in function(plot_source, signature)
    team = (DLL / "CvTeam.cpp").read_text()
    assert "processTech(eIndex," in function(team, "void CvTeam::setHasTech")
    tech = function(team, "void CvTeam::processTech")
    assert "pWorkedCity->updateImprovementCityCommerceFromTraitsAndCivics(true)" in tech
    assert "pWorkedCity->AI_setAssignWorkDirty(true)" in tech


def test_worked_trait_references_resolve_after_buildings_and_validate_type_identity():
    loader = (DLL / "CvXMLLoadUtilitySet.cpp").read_text()
    assert loader.index('LoadGlobalClassInfo(GC.getBuildingInfo()') < loader.index(
        "if (!GC.getTraitInfo((TraitTypes)i).readPass3())")
    source = (DLL / "CvInfos.cpp").read_text()
    third = function(source, "bool CvTraitInfo::readPass3")
    for term in ("getNumTechInfos()", "getNumBuildingInfos()", "getNumImprovementInfos()",
                 "GC.getTechInfo(m_eWorkedPlotPrereqTech).getType()",
                 "GC.getBuildingInfo(m_eWorkedPlotPrereqBuilding).getType()",
                 "GC.getImprovementInfo((ImprovementTypes)iType).getType()",
                 "conflicting worked-plot improvement lists"):
        assert term in third
    read = function(source, "bool CvTraitInfo::read(CvXMLLoadUtility")
    assert "iWorkedChannels == 0" in read
    for channel in ("Production", "Gold", "Research", "Culture", "Cap"):
        assert f'&m_iWorkedPlot{channel}, "iWorkedPlot{channel}", 0' in read


def test_conditional_improvement_resource_yields_are_direct_map_yields():
    infos = (DLL / "CvInfos.cpp").read_text()
    read = function(infos, "bool CvTraitInfo::read(CvXMLLoadUtility")
    for field in ("ConditionalImprovementBonusFood", "ConditionalImprovementBonusProduction",
                  "ConditionalImprovementBonusCommerce"):
        assert f'&m_i{field}, "i{field}", 0' in read
    assert "ConditionalImprovementType" in read
    assert "ConditionalBonusType" in read
    plot = function((DLL / "CvPlot.cpp").read_text(), "int CvPlot::calculateImprovementYieldChange")
    assert "kTrait.getConditionalImprovementType() == eImprovement" in plot
    assert "kTrait.getConditionalBonusType() == eBonus" in plot
    assert "iYield += kTrait.getConditionalImprovementBonusYieldChange(eYield);" in plot


def test_worked_rules_reach_governor_workers_chopping_roads_and_buildings():
    source = (DLL / "CvCityAI.cpp").read_text()
    governor = function(source, "int CvCityAI::AI_plotValue")
    assert "getWorkedPlotMarginal(pPlot, bRemove)" in governor
    assert governor.index("iYieldValue /= 16") < governor.index("iValue += std::max(0, iWorkedPlotValue)")
    build = function(source, "void CvCityAI::AI_bestPlotBuild")
    assert build.count("AI_workedPlotBuildValue(") == 5
    assert "if (iTempValue > 0 || bWorkedPlotRules)" in build
    assert "(iTempValue + iWorkedChange) * 5 * 300" in build
    assert "workedBuildingBonus.production * 6" in function(source, "int CvCityAI::AI_buildingValueThreshold")


def test_commerce_breakdown_includes_all_trait_sources_without_double_counting():
    source = (DLL / "CvGameTextMgr.cpp").read_text()
    commerce = function(source, "void CvGameTextMgr::setCommerceHelp")
    assert "city.getTraitSpecialistCommerce(eCommerceType)" in commerce
    assert "appendWorkedPlotCityHelp(szBuffer, city, NO_YIELD, eCommerceType)" in commerce
    assert "city.getImprovementCityCommerceFromTraitsAndCivics(eCommerceType, false) - iWorkedCommerce" in commerce
    assert "appendWorkedPlotCityHelp" in function(source, "void CvGameTextMgr::setYieldHelp")
    import xml.etree.ElementTree as ET
    text = ROOT / "CoreFiles/Sid Meier's Civilization IV Beyond the Sword/Beyond the Sword/Assets/XML/Text/ZZZ_CIV4GameText_ExpansionRules.xml"
    records = ET.parse(text).getroot()
    ns = {"f": "http://www.firaxis.com"}
    keys = {record.findtext("f:Tag", namespaces=ns) for record in records}
    used = set(re.findall(r'"(TXT_KEY_(?:TRAIT|CITY)_EXP_(?:WORKED|VETERAN)[^"]*|TXT_KEY_EXP_WORKED[^"]*)"', source))
    assert used <= keys
    for record in records:
        for language in ("English", "French", "German", "Italian", "Spanish"):
            assert record.findtext(f"f:{language}", namespaces=ns)


def test_veteran_garrison_counts_owned_living_land_combat_units_once():
    city = (DLL / "CvCity.cpp").read_text()
    qualifies = function(city, "bool CvCity::qualifiesVeteranGarrison")
    for term in ("pUnit->getOwnerINLINE() == getOwnerINLINE()", "pUnit->getDomainType() == DOMAIN_LAND",
                 "pUnit->canFight()", "pUnit->isAnimal()", "pUnit->isCargo()", "pUnit->isDead() || pUnit->isDelayedDeath()",
                 "pUnit->getLevel(), iMinimumLevel"):
        assert term in qualifies
    detector = function(city, "bool CvCity::hasQualifyingVeteranGarrison")
    assert "plot()->headUnitNode()" in detector
    assert "pNode != NULL && !bQualifies" in detector
    assert "pUnit != pExcludedUnit" in detector
    assert "pExtraUnit != pExcludedUnit" in detector
    for getter, value in (("Culture", "iCulture"), ("Happiness", "iHappiness"),
                          ("ProductionModifier", "iModifier")):
        bonus = function(city, f"int CvCity::getVeteranGarrison{getter}")
        assert "hasQualifyingVeteranGarrison" in bonus
        assert f"{value} += kTrait.getVeteranGarrison{getter}();" in bonus
    base = function(city, "int CvCity::getBaseCommerceRateTimes100")
    assert "if (eIndex == COMMERCE_CULTURE)" in base
    assert "100 * getVeteranGarrisonCulture()" in base
    assert "getVeteranGarrisonHappiness()" in function(city, "int CvCity::happyLevel")
    assert "getVeteranGarrisonProductionModifier()" in function(city, "int CvCity::getBaseYieldRateModifier")
    assert "VeteranGarrison" not in function(city, "void CvCity::write")
    assert "updateVeteranGarrisonEffects()" in function((DLL / "CvGame.cpp").read_text(), "void CvGame::setFinalInitialized")


def test_veteran_garrison_invalidation_covers_unit_lifecycle_even_without_graphics_updates():
    plot = (DLL / "CvPlot.cpp").read_text()
    for signature, mutation in (("void CvPlot::addUnit", "m_units.insertAtEnd"),
                                ("void CvPlot::removeUnit", "m_units.deleteNode")):
        block = function(plot, signature)
        refresh = block.index("getPlotCity()->updateVeteranGarrisonEffects()")
        assert block.index(mutation) < refresh < block.index("if (bUpdate)")
    unit = (DLL / "CvUnit.cpp").read_text()
    for signature in ("void CvUnit::setLevel", "void CvUnit::setTransportUnit",
                      "void CvUnit::setBaseCombatStr", "void CvUnit::setDamage", "void CvUnit::startDelayedDeath"):
        assert "updateVeteranGarrisonCommerce()" in function(unit, signature)
    death = function(unit, "void CvUnit::startDelayedDeath")
    assert death.index("m_bDeathDelay = true") < death.index("updateVeteranGarrisonCommerce()")
    refresh = function(unit, "void CvUnit::updateVeteranGarrisonCommerce")
    assert "pPlot != NULL && pPlot->getPlotCity() != NULL" in refresh
    assert "pPlot->getPlotCity()->updateVeteranGarrisonEffects()" in refresh


def test_veteran_garrison_ai_values_all_marginal_effects_without_overriding_defense_requirements():
    ai = function((DLL / "CvUnitAI.cpp").read_text(), "bool CvUnitAI::AI_guardCityMinDefender")
    assert "if (iDefendersHave < iDefendersNeed)" in ai
    assert "pLoopCity->getVeteranGarrisonCulture(this)" in ai
    assert "pLoopCity->getVeteranGarrisonHappiness(this)" in ai
    assert "pLoopCity->getVeteranGarrisonProductionModifier(this)" in ai
    assert "pPlotCity->getVeteranGarrisonCulture(NULL, this)" in ai
    assert "2 * (iGarrisonGain - iGarrisonLoss)" in ai
    selection = function((DLL / "CvSelectionGroupAI.cpp").read_text(), "CvUnit* CvSelectionGroupAI::AI_ejectBestDefender")
    assert "getVeteranGarrisonCulture(NULL, pLoopUnit)" in selection
    assert "getVeteranGarrisonHappiness(NULL, pLoopUnit)" in selection
    assert "getVeteranGarrisonProductionModifier(NULL, pLoopUnit)" in selection
    assert "std::min(60, iRetainedValue * 10)" in selection
