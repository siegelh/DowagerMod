# DLL Tracing Workflow

## Purpose

This documents the lightweight logging infrastructure kept in the BtS DLL so future debugging does not have to start from scratch.

The current design goal is:

- tracing infrastructure remains available
- tracing is off by default for normal play
- heavy city/luxury tracing is opt-in

## Log File Location

The DLL writes the trace beside the loaded DLL as:

- `CvGameCoreDLL_trace.log`

Typical live path:

- [CvGameCoreDLL_trace.log](/C:/Program%20Files%20(x86)/Steam/steamapps/common/Sid%20Meier%27s%20Civilization%20IV%20Beyond%20the%20Sword/Beyond%20the%20Sword/Assets/CvGameCoreDLL_trace.log)

## Runtime Toggles

Tracing is controlled at DLL process attach, so restart the game after changing these.

### Generic DLL trace

Enable generic tracing by either:

- creating an empty file beside the loaded DLL named `CvGameCoreDLL_trace.on`
- or setting environment variable `CIV4_DLL_TRACE=1`

This enables normal `dllTrace(...)` output such as:

- save/load tracing
- explicit debug lines left in code
- DLL attach/detach trace lines

### Heavy city / luxury trace

Enable the expensive city-industry tracing by either:

- creating an empty file beside the loaded DLL named `CvGameCoreDLL_city_trace.on`
- or setting environment variable `CIV4_DLL_CITY_TRACE=1`

This controls the very verbose logs in [CvCity.cpp](/c:/DowagerMod/third_party/beyond-the-sword-sdk/CvGameCoreDLL/CvCity.cpp), including:

- luxury activation lines
- luxury free-bonus delta lines
- city radius audits
- per-plot spice audits

## Crash Logging

Crash logging is still allowed even when generic tracing is disabled.

That means `CRASH` category lines can still be emitted by the unhandled exception filter in:

- [CvGameCoreDLL.cpp](/c:/DowagerMod/third_party/beyond-the-sword-sdk/CvGameCoreDLL/CvGameCoreDLL.cpp)

The exception filter also writes a crash-only `MiniDumpNormal` file under:

```text
%LOCALAPPDATA%\DowagerMod\CrashReports\Pending
```

This is not continuous telemetry. No dump is written during ordinary play.
Normal DLL startup prunes the directory to the newest three dumps and a maximum
of 250 MB. Dump failure is logged and does not suppress normal Windows crash
handling.

After a crash, run `Report DowagerMod Crash.bat` before relaunching Civ4. A new
DLL process attach resets `CvGameCoreDLL_trace.log`. The reporter copies the
newest dump, trace, save, hashes and related evidence into a local ZIP; see
[CRASH_REPORTING.md](CRASH_REPORTING.md).

## How To Add Logging

### Basic logging

Use:

```cpp
dllTrace("SAVE", "BEGIN CvPlayer::read id=%d", (int)m_eID);
```

Current common categories:

- `SAVE`
- `CITY`
- `DLL`
- `CRASH`

### For hot paths

Do not build expensive strings unconditionally in tight loops.

Guard them like this:

```cpp
if (isCityTraceEnabled())
{
    dllTrace("CITY", "Luxury activation city=%d building=%s", getID(), kBuilding.getType());
}
```

or:

```cpp
if (isDllTraceEnabled())
{
    dllTrace("SAVE", "END CvPlot::read x=%d y=%d", m_iX, m_iY);
}
```

This matters because otherwise the string formatting and helper calls still run even when tracing is disabled.

### For structured one-off investigations

If a bug is in a hot system such as city bonus updates:

1. add narrow helper functions in the target file
2. gate them behind `isCityTraceEnabled()` or `isDllTraceEnabled()`
3. keep the logs scoped to:
   - one bonus
   - one building
   - one civ
   - one city pair

That keeps the trace readable and avoids slowing the whole game unnecessarily.

## Current Trace-Related Code

Core infrastructure:

- [CvGameCoreDLL.h](/c:/DowagerMod/third_party/beyond-the-sword-sdk/CvGameCoreDLL/CvGameCoreDLL.h)
- [CvGameCoreDLL.cpp](/c:/DowagerMod/third_party/beyond-the-sword-sdk/CvGameCoreDLL/CvGameCoreDLL.cpp)

Important exported helpers:

- `dllTrace(...)`
- `isDllTraceEnabled()`
- `isCityTraceEnabled()`

## Build / Deploy Workflow

After editing DLL code under:

- [CvGameCoreDLL](/c:/DowagerMod/third_party/beyond-the-sword-sdk/CvGameCoreDLL)

run:

```powershell
.\tools\test_gate.ps1 -CheckDll
```

That gate calls `tools\build_civ4_dll.ps1` without `-NoDeploy`: it builds
from `third_party\beyond-the-sword-sdk\CvGameCoreDLL`, backs up the current
repo-mirror DLL, and replaces:

- [CvGameCoreDLL.dll](/c:/DowagerMod/CoreFiles/Sid%20Meier%27s%20Civilization%20IV%20Beyond%20the%20Sword/Beyond%20the%20Sword/Assets/CvGameCoreDLL.dll)

For compile-only validation without replacing the repo-mirror DLL, run:

```powershell
.\tools\build_civ4_dll.ps1 -NoDeploy
```

To deploy the repo mirror to the live install, use:

- [install.py](/c:/DowagerMod/CoreFiles/install.py)

## Recommended Future Workflow

When chasing a new DLL bug:

1. run the post-crash reporter and preserve the save/minidump first
2. reproduce from the save
3. turn on generic trace only if the first evidence is insufficient
4. reproduce once
5. if that is not enough, turn on a narrowly relevant heavy trace
6. remove or gate the heavy logs again once the bug is understood

## Current Status

As of 2026-03-02:

- generic DLL tracing is available but off by default
- heavy luxury/city tracing is available but off by default
- crash-only bounded minidumps are available without enabling either trace
- this keeps the debug tooling available without leaving the game in a permanently slow trace-heavy state

## Always-On Diagnostics (CvDiagnostics)

Added 2026-12-12. Unlike the traces above, these are always on because they do
no per-event file I/O.

- **Flight recorder**: `DIAG_MARK("fmt %d", a, b, c)` stores the last 1024
  events in memory (format strings are only formatted when written). Marks sit
  in `CvGame::update/doTurn`, player/team/unit/selection-group/city AI entry
  points and landmark AI scoring. Use string literals with up to three `%d`.
- **Hang watchdog**: a background thread started on the first
  `CvGame::update`. If the game thread stays inside `CvGame::update` with no
  new mark for the timeout (default 60 s), it writes
  `DowagerMod-Hang-<stamp>.dmp` plus `DowagerMod-Hang-<stamp>-flight.txt` to
  `%LOCALAPPDATA%\DowagerMod\CrashReports\Pending` (max 3 reports per
  session). It never reads or writes game state, so it cannot desync
  multiplayer.
  - Timeout: `CvGameCoreDLL_watchdog.cfg` next to the DLL (seconds, `0`
    disables) or `CIV4_DLL_WATCHDOG_SECONDS`.
  - Self-test: `CvGameCoreDLL_diag_stall.on` next to the DLL (or
    `CIV4_DLL_DIAG_STALL=1`) makes the first game turn sleep past the timeout.
- **Endless AI turn**: if an AI player still has a ready unit after 1000
  consecutive non-busy move passes, a `CHECK ai.turnNotEnding` is recorded and
  an `AiStuck` dump + flight report is written.
- **Release checks**: `DIAG_CHECK(cond, "CHECK ...", a, b, c)` records a
  failure in the flight recorder and counter (and in the trace log when
  tracing is on). Current checks: `group.stuckInLoop`,
  `city.pillageChainCycle`, `ai.turnNotEnding`.
- **Turn timing log**: `%LOCALAPPDATA%\DowagerMod\Diagnostics\turns.log`, one
  line per game turn (`wallMs`, `checks`, `marks`) and per alive player
  (`cities`, `units`, `doTurnMs`, `unitAiMs`, `unitPasses`). The previous
  session is kept as `turns.prev.log`.
- **Crash dumps** also get a `-flight.txt` report.

Pure logic lives in `CvDiagnosticsCore.h` and is tested by
`tools\tests\diagnostics_core_test.cpp` via `tools\test_native.ps1`.

## Symbols And Reading Dumps

Release builds use `/Zi` + `/DEBUG /OPT:REF /OPT:ICF`, so code stays optimized
and a PDB is produced. `tools\build_civ4_dll.ps1` archives each DLL with its
PDB under `%LOCALAPPDATA%\DowagerMod\Symbols\<dll sha256>\` (override with
`DOWAGER_SYMBOL_STORE`). Players never receive PDBs; keep the archive on the
machine that builds releases.

```powershell
python tools\symbolize_dump.py <dump.dmp>
```

finds the matching build by PE timestamp/size and prints the stuck or faulting
thread with function names and source lines, using the Windows `dbghelp.dll`
(no debugger install needed). The DLL omits frame pointers, so later frames
in the stack scan can include stale entries; the first frames are reliable.
