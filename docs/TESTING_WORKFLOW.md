# Testing Workflow

## Goal

Catch XML and DLL regressions before manual install and game launch.

## Commands

Run from repo root.

1. Smart changed-file gate (daily default):

```powershell
.\tools\test_gate.ps1
```

2. Smart changed-file gate with DLL compile when needed:

```powershell
.\tools\test_gate.ps1 -CheckDll
```

3. XML-only full sweep:

```powershell
.\tools\test_xml.ps1 -All
```

4. Full gate (all XML + DLL build):

```powershell
.\tools\test_full.ps1
```

5. Native pure-logic tests (no game needed; also run by the gate after a DLL build):

```powershell
.\tools\test_native.ps1
```

6. AI autoplay integration test on the real game (release check; needs a local
   Civ4 install, takes the screen for a few minutes). See
   [`AUTOPLAY_TESTING.md`](AUTOPLAY_TESTING.md):

```powershell
.\tools\test_autoplay.ps1
```

## What each command does

`test_gate.ps1`
- Runs XML validation against changed BTS XML files.
- If an XML schema file changed, it also validates all XML that reference that schema via `x-schema:...`.
- In default mode, skips DLL build for fast XML-focused feedback.
- With `-CheckDll`, compiles `CvGameCoreDLL.dll` only when DLL source files changed, then runs `test_native.ps1`.
- The DLL compile path deploys by default: `test_gate.ps1 -CheckDll` calls
  `build_civ4_dll.ps1` without `-NoDeploy`, so it backs up the current
  repo-mirror DLL and replaces `Beyond the Sword/Assets/CvGameCoreDLL.dll`.
- For compile-only validation, run `.\tools\build_civ4_dll.ps1 -NoDeploy` directly.
- Changed-file selection is based on git diff plus untracked files, so noisy worktrees can widen the validation set.

`test_xml.ps1 -All`
- Validates all BTS XML files under:
- `CoreFiles/Sid Meier's Civilization IV Beyond the Sword/Beyond the Sword/Assets/XML`

`test_full.ps1`
- Always runs full XML validation and the same deploying DLL build path used by `test_gate.ps1 -CheckDll`.

## Failure behavior

- XML failures report file, line, column, and parser reason.
- Any XML validation failure fails the gate.
- Any DLL build or native test failure fails the gate.

## Before a release friends will install

1. `.\tools\test_gate.ps1 -CheckDll` passes.
2. `.\tools\test_autoplay.ps1` passes (default 120 turns), plus
   `-Turns 200 -MapSeed 3001 -SyncSeed 4001` for DLL/AI changes.

## Required manual smoke test for gameplay changes

- Gate scripts are necessary but not sufficient for gameplay-affecting work.
- After any gameplay change, also run the minimum smoke test in [`MANUAL_SMOKE_TESTS.md`](MANUAL_SMOKE_TESTS.md).
- Gameplay changes include XML, Python, DLL, UI, art-reference, entrypoint, and persistence changes that can alter in-game behavior.

## Optional: enforce locally with pre-commit hook

1. Set repo hooks path once:

```powershell
git config core.hooksPath .githooks
```

2. Commit as usual. The hook runs `.\tools\test_gate.ps1` and blocks commit on failure.
