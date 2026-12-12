# Lumber Mill Forestry Rework

- Status: `in_progress` (implemented; awaiting playtest)
- Owner / agent: Copilot CLI with user
- Last updated: `2026-12-11`

## Problem Statement

- Task: make Lumber Mills worth building.
- Current observed behavior: no civic boosts Lumber Mills (only the Forestry Commission does), so forests get chopped for Workshops/Farms or kept as Forest Preserves under Environmentalism.
- Why this is a real repo/code problem: `CIV4CivicInfos.xml` economy civics boost every other core improvement; Industrial Zone adjacency (`CvPlot::accumulateLandmarkAdjacency`) ignored Lumber Mills.

## Scope (user-approved choices)

- L1 Forest Stand: Lumber Mill +1 Production per 3 adjacent Forest tiles (any owner; wild, milled or preserved), cap +3 (user-selected). With 8 neighbours the practical maximum is +2 (6-8 Forests).
- L2 Industrial Zone: +2 Production per adjacent owned Lumber Mill.
- L3 Timber Yard: Workshop +1 Production if at least one adjacent owned Lumber Mill (flat, not per Mill).
- C1 Environmentalism: Lumber Mill +1 Production +1 Commerce.

## Non-Goals

- No State Property change, no new info types (old saves keep loading), no Sacred Grove change, no Civilopedia override of stock Lumber Mill/Workshop keys.

## Trusted Sources Of Truth

- `third_party/beyond-the-sword-sdk/CvGameCoreDLL/CvPlot.cpp`: `calculateImprovementYieldChange` -> `getForestryAdjacencyYield`; `accumulateLandmarkAdjacency` (Industrial Zone).
- Neighbor refresh: `updateLandmarkYieldsInRange(1)` already runs from `setOwner`, `setPlotType`, `setTerrainType`, `setFeatureType`, `setBonusType`, `setImprovementType`.
- Tooltips: `CvGameTextMgr::setForestryAdjacencyHelp` (map hover + build-action hover), Industrial Zone breakdown line.
- Text: `ZZZ_CIV4GameText_Landmarks.xml`.
- Civic: `CIV4CivicInfos.xml` (`CIVIC_ENVIRONMENTALISM`).

## Example yields (grassland Forest Lumber Mill)

| Situation | F / P / C |
|---|---|
| Before | 2 / 2 / 0 |
| Forest edge (3-5 adjacent Forests) | 2 / 3 / 0 |
| Deep forest (6-8) | 2 / 4 / 0 |
| Deep forest + Environmentalism | 2 / 5 / 1 |
| + Forestry Commission + Railroad | 3 / 7 / 1 |

## Validation Plan

- `python -m pytest tools/tests -q -p no:cacheprovider`
- `.\tools\test_gate.ps1 -CheckDll`
- Manual smoke: `docs/MANUAL_SMOKE_TESTS.md` "Lumber Mill forestry".

## Risks / Rollback

- Balance: deep-forest Lumber Mills late game (3/7/1) may outclass hill Mines; lower `LUMBERMILL_FOREST_STAND_CAP` in `CvPlot.h` if so.
- Worker AI values the Forest Stand of the tile it improves, but not the bonus it removes from neighboring Mills when chopping.
- Rollback: revert the commit; no save-format change.
