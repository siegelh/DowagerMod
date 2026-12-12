# Diagnostics, Hang Watchdog And AI Autoplay Testing

- Status: `complete` (branch `diagnostics-autoplay`, not merged into new-leaders)
- Owner / agent: Copilot CLI session 2026-12-12
- Last updated: `2026-12-12`

## Problem Statement

- Task: make freezes and crashes self-explaining and add an end-to-end test that plays the real game.
- Current observed behavior: a multiplayer game on new-leaders froze around turn 85; no evidence existed because only crashes (exceptions) wrote dumps, the DLL shipped without symbols, release `FAssert`s are compiled out, and nothing exercised the game unattended.
- Why this is a real repo/code problem: there was no way to learn what a hang was doing, and no regression test above XML/schema/source checks.

## Scope

- Release PDBs archived per DLL hash; `tools/symbolize_dump.py` (stdlib + Windows dbghelp).
- `CvDiagnostics` (flight recorder, hang watchdog, endless-AI-turn detector, `DIAG_CHECK`, `turns.log`), pure logic in `CvDiagnosticsCore.h` with native tests (`tools/test_native.ps1`, wired into the gate).
- Crash reporter collects hang/stuck dumps, flight reports and turn logs.
- `tools/test_autoplay.ps1` + `Assets/Python/CvDowagerAutoplay.py` (marker-gated).
- Installer enforces fast log settings (`LoggingEnabled=1`, `SynchLog/RandLog/MessageLog=0`); installer exe rebuilt.
- Fix found by the new tooling: unbounded pillage-chain walk in `CvCityAI::AI_bestPlotBuild`.

## Non-Goals

- No multiplayer/out-of-sync harness, no gameplay/balance changes, no merge into new-leaders.

## Trusted Sources Of Truth

- `third_party/beyond-the-sword-sdk/CvGameCoreDLL/CvDiagnostics.{h,cpp}`, `CvDiagnosticsCore.h`, `CvGameCoreDLL.cpp` (dump writer), `Makefile` (Release `/Zi` + `/DEBUG`).
- Hooks: `CvGame::update/doTurn/updateMoves`, `CvPlayer::doTurn`, `CvPlayerAI::AI_doTurnPre/Post/AI_unitUpdate/AI_doDiplo`, `CvTeamAI::AI_doTurnPre/AI_doWar`, `CvSelectionGroupAI::AI_update`, `CvUnitAI::AI_update/AI_scoreLandmarkBuild`, `CvCity::doTurn`, `CvCityAI::AI_doTurn/AI_chooseProduction`.
- `tools/build_civ4_dll.ps1`, `tools/test_gate.ps1`, `tools/test_native.ps1`, `tools/test_autoplay.ps1`, `tools/report_crash.ps1`, `CoreFiles/install.py`.

## Root Cause Of The Freeze (evidence)

- First unattended autoplay (random seed) hung at turn 107. Watchdog dump, symbolized: game thread at `CvCityAI::AI_bestPlotBuild` `cvcityai.cpp:8128`, called from `AI_updateBestBuild` <- `AI_updateWorkersNeededHere` <- `CvCityAI::AI_doTurn`.
- That line walks `getImprovementPillage()` until `NO_IMPROVEMENT`. `IMPROVEMENT_EXP_ROYAL_CANAL_PILLAGED` and `IMPROVEMENT_EXP_CARAVAN_STATION_PILLAGED` pillage into themselves (required by `CvImprovementInfo::resolveCityBuildRules`, added in `592c80219`), so any city evaluating a tile with a Royal Canal or Caravan Station (intact or pillaged) loops forever.
- Deterministic repro: `test_autoplay.ps1 -Turns 15 -InjectImprovement IMPROVEMENT_EXP_CARAVAN_STATION -InjectTurn 3` with the pre-fix DLL hangs at turn 3 (dump at `cvcityai.cpp:8130`); with the fix it passes (12-13 loop tiles on the map, 0 checks). Same for `IMPROVEMENT_EXP_ROYAL_CANAL`.
- Fix: stop on a self-loop and bound the walk by the number of improvement types (`DIAG_CHECK city.pillageChainCycle` if the bound is ever hit). Static guard: `tools/tests/test_pillage_chain_guard.py` (fails on the old code).

## Validation

- `python -m pytest tools/tests -q -p no:cacheprovider`: only the known pre-existing trait-manifest failure.
- `.\tools\test_gate.ps1 -CheckDll`: DLL build + native tests.
- `.\tools\test_crash_reporter.ps1`: PASS (hang dump + flight report packaged).
- Autoplay: seed 1001/2002 140 turns PASS; seed 3001/4001 180 turns PASS (pre-fix DLL, no loop tiles); injection scenarios as above; fixed DLL seed 3001/4001 200 turns (see final summary).
- Manual multiplayer smoke test: not run.

## Risks / Rollback

- All players must install the same DLL (as for any DLL change).
- Unattended save loading is not supported (`spLoad` and `/FXSLOAD` stayed at the main menu); tests use fixed-seed new games plus injection.
- PDBs live only on the build machine (`%LOCALAPPDATA%\DowagerMod\Symbols`); dumps from builds made elsewhere can only be symbolized there.
- Rollback: revert the branch commits; no save-format change, no new info types.

## Follow-up Tasks

- Merge into new-leaders after review, reinstall for all players.
- Add more `DIAG_CHECK`s as incidents reveal invariants; consider a two-instance multiplayer OOS harness.
