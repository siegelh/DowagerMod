#pragma once

#ifndef CV_DIAGNOSTICS_H
#define CV_DIAGNOSTICS_H

// Always-on, low-cost runtime diagnostics (see docs/DLL_TRACING_WORKFLOW.md):
// - flight recorder: in-memory ring of the last DiagCore::RING_SIZE marks, only
//   written to disk on crash or hang;
// - hang watchdog: background thread that writes a minidump + flight recorder
//   when CvGame::update makes no progress for the configured timeout;
// - endless-AI-turn detector for AI players whose units never finish moving;
// - per-player turn timing log (one line per player per game turn);
// - release-safe DIAG_CHECK invariants recorded into the flight recorder.
// None of this reads or writes synchronized game state from the watchdog
// thread, so it cannot cause multiplayer desyncs.

#include "CvDiagnosticsCore.h"

enum DiagTimerSlot
{
	DIAG_TIMER_PLAYER_DO_TURN = 0,
	DIAG_TIMER_UNIT_AI,
	NUM_DIAG_TIMERS
};

void diagMark(const char* pszFormat, int iA = 0, int iB = 0, int iC = 0);
void diagCheckFailed(const char* pszFormat, int iA = 0, int iB = 0, int iC = 0);
void diagSetPlayerContext(int iPlayer);
void diagEnterBusy();
void diagLeaveBusy();
void diagOnGameTurnStart(int iEndingTurn);
void diagNoteAiUnitPass(int iPlayer, bool bStuck);
void diagAddPlayerTime(int iPlayer, DiagTimerSlot eSlot, unsigned long ulMs);
// Writes the flight recorder report for a crash/hang; pszDumpPath may be NULL.
void diagWriteReport(const char* pszKind, const char* pszReason, const char* pszDumpPath);
int diagCheckFailureCount();

// Implemented in CvGameCoreDLL.cpp (shared with the crash filter).
const char* getDowagerDllDirectory();
const char* getDowagerCrashDumpDirectory();
bool writeDowagerMiniDump(const char* pszKind, EXCEPTION_POINTERS* pExceptionInfo, char* pszDumpPath, size_t iDumpPathSize, unsigned long& iError);

#define DIAG_MARK diagMark
#define DIAG_CHECK(cond, fmt, a, b, c) do { if (!(cond)) { diagCheckFailed((fmt), (a), (b), (c)); } } while (0)

class DiagBusyScope
{
public:
	DiagBusyScope() { diagEnterBusy(); }
	~DiagBusyScope() { diagLeaveBusy(); }
};

class DiagPlayerTimer
{
public:
	DiagPlayerTimer(int iPlayer, DiagTimerSlot eSlot);
	~DiagPlayerTimer();
private:
	int m_iPlayer;
	DiagTimerSlot m_eSlot;
	unsigned long m_ulStart;
};

#endif
