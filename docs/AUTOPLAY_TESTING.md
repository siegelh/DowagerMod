# Autoplay Testing

## Purpose

`tools\test_autoplay.ps1` is the end-to-end integration test: it starts the
real game on this PC, lets the AI play every civilization for N turns, and
fails on crashes, hangs, endless AI turns, Python errors, DLL `DIAG_CHECK`
failures and game-state sanity failures. It needs a local Civ4 BtS install and
takes a few minutes per 100 turns, so it is a release check, not part of the
per-edit gate.

## Run it

```powershell
# Default: fixed seeds, 120 turns, this repo's DLL + Python
.\tools\test_autoplay.ps1

# Longer game / other map
.\tools\test_autoplay.ps1 -Turns 200 -MapSeed 3001 -SyncSeed 4001

# Test an archived build (e.g. bisecting): any DLL in the symbol store
.\tools\test_autoplay.ps1 -DllPath "$env:LOCALAPPDATA\DowagerMod\Symbols\<sha256>\CvGameCoreDLL.dll"

# Scenario: force a specific improvement next to every first city at turn 3
.\tools\test_autoplay.ps1 -Turns 15 -InjectImprovement IMPROVEMENT_EXP_CARAVAN_STATION -InjectTurn 3
```

Close Civ4 first. The window opens (windowed mode) and plays itself; leave it
alone. The runner prints progress every 10 turns and a final summary:

```text
[AUTOPLAY] result=PASS
[AUTOPLAY] turns_expected=200 turns_reached=200
[AUTOPLAY] turn_lines=201 driver_errors=0 sanity_failures=0 dll_check_failures=0
[AUTOPLAY] slowest_turn=turn=136 wallMs=12343 checks=0 marks=102824
[AUTOPLAY] evidence=%LOCALAPPDATA%\DowagerMod\Autoplay\runs\<stamp>-<label>
```

Exit code is 0 for PASS and 1 for FAIL.

## How it works

1. Backs up `Documents\My Games\Beyond the Sword\CivilizationIV.ini` and every
   installed file it replaces (into the run folder `backup\`).
2. Copies this repo's `CvGameCoreDLL.dll` (or `-DllPath`) and changed
   `Assets\Python\*.py` into the live install. Nothing else is touched; run the
   installer first if XML/art changed.
3. Writes `CvGameCoreDLL_watchdog.cfg` (default 60 s) next to the DLL.
4. Sets `FullScreen=0`, `NoIntroMovie=1`, `QuickStart=1`, `Autorun=1`,
   `AutorunTurnLimit`, `MapRandSeed`, `SyncRandSeed` in the ini. QuickStart
   creates a new game from the ini settings and Autorun hands every player to
   the AI. Fixed seeds make the map and the game reproducible.
5. Writes `%LOCALAPPDATA%\DowagerMod\Autoplay\autoplay.cfg`, which activates
   `Assets\Python\CvDowagerAutoplay.py` (dormant otherwise). Each game turn it
   appends `progress.txt`, runs sanity checks (gold >= 0, cities/units on valid
   owned plots, city counts) and records any driver error in `errors.txt`.
6. Polls progress, `CrashReports\Pending` and the process. Stops on: stop turn
   reached, a new hang/stuck/crash report, the game exiting, no turn progress
   for `-StallMinutes`, or `-TimeoutMinutes`.
7. Kills Civ4, collects evidence (`progress.txt`, `sanity.txt`, `errors.txt`,
   `turns.log`, new dumps and flight reports, Python logs), then **always**
   restores the ini and installed files, even on failure.

## Reading a failure

- `reason=diagnostics report written: DowagerMod-Hang-...dmp`: the watchdog
  caught a hang. Symbolize it:

  ```powershell
  python tools\symbolize_dump.py "<run folder>\DowagerMod-Hang-....dmp"
  ```

  and read the matching `*-flight.txt` (last 1024 game events).
- `dll_check_failures>0`: a `DIAG_CHECK` fired; the `CHECK ...` lines are in
  the flight recorder of any report, and the per-turn `checks=` column in
  `turns.log` shows when.
- `sanity_failures>0`: see `sanity.txt`.
- `Civ4 exited unexpectedly`: crash; the crash dump + flight report are in the
  run folder and `Report DowagerMod Crash.bat` can package them.

## Reproducing and bisecting

Fixed seeds plus the same DLL and Python reproduce the same game. To find
which change broke something, run the same seed against older builds with
`-DllPath` (every DLL built by `tools\build_civ4_dll.ps1` is archived under
`%LOCALAPPDATA%\DowagerMod\Symbols\<sha256>\`), or check out older commits and
rebuild.

Loading an existing save unattended is not supported: `GameType=spLoad` and
`/FXSLOAD=<save>` both left Civ4 at the main menu in testing (2026-12-12).
Use a fixed-seed new game, plus `-InjectImprovement` when a specific map
feature is needed to trigger a bug.

## Known regression scenario

The turn-85-to-107 freeze (2026-12-11/12) was `CvCityAI::AI_bestPlotBuild`
walking the pillage chain of the Royal Canal / Caravan Station, whose pillaged
forms pillage into themselves. Regression check:

```powershell
.\tools\test_autoplay.ps1 -Turns 15 -InjectImprovement IMPROVEMENT_EXP_CARAVAN_STATION -InjectTurn 3
.\tools\test_autoplay.ps1 -Turns 15 -InjectImprovement IMPROVEMENT_EXP_ROYAL_CANAL -InjectTurn 3
```

The pre-fix DLL hangs at turn 3 (watchdog dump at `cvcityai.cpp:8130`); the
fixed DLL plays through. `tools\tests\test_pillage_chain_guard.py` guards the
same bug statically.

## Limits

- Single machine, AI only: no multiplayer/out-of-sync coverage, and UI or art
  paths the AI never exercises are not covered.
- Turn 0 starts from QuickStart's ini settings (map script, world size, speed).
- It does not judge balance or fun; manual smoke tests in
  `docs/MANUAL_SMOKE_TESTS.md` still apply to gameplay changes.
