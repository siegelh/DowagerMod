# Corporation Gold/Tech Rebalance and Research Campus Cluster Scaling

- Status: `implementation complete; installed-game validation pending`
- Owner / agent: GitHub Copilot
- Last updated: `2026-12-11`
- Follow-up: In-game checks belong on issue #161 (playtest checklist).

## Problem Statement

- Task: buff Corporation gold, move Corporation HQ tech gates next to the
  Corporation tech, and make Research Campus clusters scale exponentially.
- Observed behavior before this change:
  - Provisions and Court produced 1 gold per distinct good, roughly equal to
    their ~1 gold-per-good upkeep, so they netted about zero. Luxury netted
    about +14 per city.
  - Every HQ needed its own tech plus `TECH_CORPORATION`. Four of the own techs
    came well before Corporation, so they were redundant; Provisions
    (Refrigeration) and Media (Mass Media) came far after it.
  - Research Campus gave +6 per adjacent Campus (maximum four), which grows
    roughly linearly, so long mountain ridges stayed weak.

## Approved Decisions (user, 2026-12-11)

- Gold per distinct good (`CommercesProduced` gold, hundredths):
  - Provisions (`CORPORATION_1`) 100 -> 200
  - Hospitality (`CORPORATION_2`) 200 -> 350
  - Luxury (`CORPORATION_3`) 350 (unchanged)
  - Court (`CORPORATION_4`) 100 -> 300
  - Aromatics (`CORPORATION_5`) 250 -> 400
  - Media (`CORPORATION_6`) 200 -> 300
- Corporation techs (`CorporationInfo/TechPrereq` and HQ `PrereqTech`, with HQ
  `TechTypes` holding the second requirement):
  - Provisions: Biology + Corporation
  - Media: Electricity + Corporation
  - All others: Corporation only
- Founding: Corporation tech(s) + Great Merchant only (user chose "fix the
  text", not "enforce composites"). The DLL gate
  `CvPlayer::hasActiveCorporationFoundingPrereqs` is data-driven and enforced
  `iFoundingMinActiveBuildingClasses` = 3; that is now 0 for `CORPORATION_1..6`
  (it returns true when the minimum is 0, and the DLL tooltip line is skipped).
  The advisor shows "Found: Corporation tech + Great Merchant" and marks a
  corporation ready once its HQ techs are known; corporation pedia/strategy and
  the Corporations concept page no longer mention a composite requirement.
- Research Campus:
  - A cluster is the 8-direction connected group of the same owner's Campuses.
  - Each Campus produces 2 + adjacent Hills + adjacent empty Peaks + the
    cluster bonus.
  - The cluster bonus is 0 for a lone Campus, otherwise
    `3 * 2^(min(N, 6) - 1)`, giving 6/12/24/48/96.
  - Foreign Campuses never join, and a cluster only counts direct adjacency
    (no radius 2).

## Runtime Paths Changed

- XML:
  - `Assets/XML/GameInfo/CIV4CorporationInfo.xml` (gold, techs, founding
    minimum 0)
  - `Assets/Python/Screens/CvIndustryAdvisor.py` and `CvIndustryFlowData.py`
    (founding hint and readiness)
  - `Assets/XML/Buildings/CIV4BuildingInfos.xml` (`BUILDING_CORPORATION_1..6`)
  - Text: `ZZZ_CIV4GameText_IndustrySupplyChains.xml` (corporation Civilopedia
    and strategy) and `ZZZ_CIV4GameText_Landmarks.xml` (Campus Civilopedia, build
    help, and the new `TXT_KEY_LANDMARK_PREVIEW_RC_CLUSTER` preview line, which
    replaces `..._RC_CAMPUS`)
- DLL, `CvPlot.cpp/.h`:
  - `accumulateLandmarkResearchCampus`, plus three new helpers:
    `researchCampusClusterBonus`, `collectResearchCampusCluster` (a
    deterministic breadth-first search bounded at 512 plots) and
    `getResearchCampusClusterGain` (marginal value: own output plus the cluster
    bonus change for every joined Campus).
  - `updateLandmarkYieldsInRange` refreshes every city assigned to any Campus in
    each affected cluster, including both halves of a split chain.
  - `LandmarkBreakdown` now has `iCampusClusterSize` and `iCampusClusterYield`.
- DLL, `CvGameTextMgr.cpp`: the preview breakdown shows the cluster line.
- DLL AI: `CvUnitAI.cpp` (Great Scientist placement) and `CvCityAI.cpp`
  (governor plot value, worker replacement) use `getResearchCampusClusterGain`.

## Validation

- `python -m pytest tools/tests -q -p no:cacheprovider`: 411 passed, plus the
  known pre-existing failure
  `test_additive_signature_manifest::test_every_trait_has_only_its_approved_additive_delta`.
- `.\tools\test_gate.ps1 -CheckDll`: XML, Py2.4, city style and DLL build all
  pass. The roster-safety step reports 145 duplicate localization keys. All of
  them are pre-existing intentional overrides of stock keys in
  `ZZZ_CIV4GameText_IndustrySupplyChains.xml`, which the changed-file validator
  surfaces whenever that file is touched. A clean HEAD checkout reports 0
  because nothing is changed there.
- Manual smoke test: not run. See the Research Campus and Corporation bullets in
  `docs/MANUAL_SMOKE_TESTS.md`.

## Risks / Notes

- Multiplayer: this changes rules and the DLL, so every player must reinstall.
  No info types were added, so existing saves should load.
- Media's founding composites need Radio or Mass Media, and its goods come from
  late wonders, so Media is still effectively late despite the Electricity gate.
- A 6-Campus ridge gives about 600 base Research (6 x (96 + terrain)) before
  modifiers. Tune `RESEARCH_CAMPUS_CLUSTER_CAP` or the base of 3 in
  `researchCampusClusterBonus` if playtesting shows this is too strong.
- `tools/apply_supply_chain_overhaul.py` is a legacy generator that still holds
  the old HQ techs. Do not rerun it without updating it.
