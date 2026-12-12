#include "CvGameCoreDLL.h"
#include "CvDiagnostics.h"

#include <stdio.h>

namespace
{
	const int DEFAULT_WATCHDOG_SECONDS = 60;
	const int WATCHDOG_POLL_MS = 1000;
	// Consecutive non-busy updateMoves passes after which an AI player still has
	// a ready unit its AI did not move: reported as an endless AI turn. Normal
	// AI turns leave no ready units after a full pass, so this never trips in
	// ordinary play; busy passes (animations) neither count nor reset.
	const int AI_STUCK_PASS_LIMIT = 1000;
	const int MAX_HANG_REPORTS_PER_PROCESS = 3;

	DiagCore::Ring g_kRing;
	volatile LONG g_iBusyDepth = 0;
	volatile int g_iTurn = -1;
	volatile int g_iPlayer = -1;
	volatile LONG g_iCheckFailures = 0;
	LONG g_iCheckFailuresAtTurnStart = 0;

	bool g_bWatchdogInitialized = false;
	int g_iWatchdogSeconds = DEFAULT_WATCHDOG_SECONDS;
	DWORD g_dwMainThreadId = 0;
	volatile LONG g_iReportsWritten = 0;
	// Report requested by the game thread (endless AI turn); written by the
	// watchdog so the dump captures the game thread wherever it is.
	volatile LONG g_iPendingReport = 0;
	char g_szPendingReason[256] = "";

	unsigned long g_aulPlayerMs[MAX_PLAYERS][NUM_DIAG_TIMERS];
	int g_aiUnitPasses[MAX_PLAYERS];
	DiagCore::StuckPassCounter g_akStuck[MAX_PLAYERS];
	bool g_bStuckLimitsSet = false;
	unsigned long g_ulTurnStartTick = 0;

	bool g_bStallTestDone = false;
	char g_szDiagDir[MAX_PATH] = "";
	bool g_bTurnLogStarted = false;

	bool diagFileExists(const char* pszPath)
	{
		DWORD dwAttributes = GetFileAttributesA(pszPath);
		return (dwAttributes != INVALID_FILE_ATTRIBUTES) && !(dwAttributes & FILE_ATTRIBUTE_DIRECTORY);
	}

	void buildDllSidePath(char* pszOut, size_t iSize, const char* pszName)
	{
		_snprintf(pszOut, iSize - 1, "%s%s", getDowagerDllDirectory(), pszName);
		pszOut[iSize - 1] = '\0';
	}

	bool envOrFlagFile(const char* pszEnv, const char* pszFlagFile)
	{
		char szValue[16];
		DWORD iLength = GetEnvironmentVariableA(pszEnv, szValue, sizeof(szValue));
		if (iLength > 0 && iLength < sizeof(szValue) && szValue[0] != '0')
		{
			return true;
		}
		char szPath[MAX_PATH];
		buildDllSidePath(szPath, sizeof(szPath), pszFlagFile);
		return diagFileExists(szPath);
	}

	int readWatchdogSeconds()
	{
		char szValue[32];
		DWORD iLength = GetEnvironmentVariableA("CIV4_DLL_WATCHDOG_SECONDS", szValue, sizeof(szValue));
		if (iLength > 0 && iLength < sizeof(szValue))
		{
			return DiagCore::parseTimeoutSeconds(szValue, DEFAULT_WATCHDOG_SECONDS);
		}

		char szPath[MAX_PATH];
		buildDllSidePath(szPath, sizeof(szPath), "CvGameCoreDLL_watchdog.cfg");
		HANDLE hFile = CreateFileA(szPath, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
		if (hFile == INVALID_HANDLE_VALUE)
		{
			return DEFAULT_WATCHDOG_SECONDS;
		}
		char szText[32];
		DWORD dwRead = 0;
		ReadFile(hFile, szText, sizeof(szText) - 1, &dwRead, NULL);
		CloseHandle(hFile);
		szText[dwRead] = '\0';
		return DiagCore::parseTimeoutSeconds(szText, DEFAULT_WATCHDOG_SECONDS);
	}

	const char* diagDirectory()
	{
		if (g_szDiagDir[0] != '\0')
		{
			return g_szDiagDir;
		}
		const char* pszPending = getDowagerCrashDumpDirectory();
		if (pszPending == NULL || pszPending[0] == '\0')
		{
			return NULL;
		}
		// <LOCALAPPDATA>\DowagerMod\CrashReports\Pending -> <LOCALAPPDATA>\DowagerMod\Diagnostics
		char szRoot[MAX_PATH];
		lstrcpynA(szRoot, pszPending, MAX_PATH);
		for (int iStrip = 0; iStrip < 2; ++iStrip)
		{
			char* pszSlash = strrchr(szRoot, '\\');
			if (pszSlash == NULL)
			{
				return NULL;
			}
			*pszSlash = '\0';
		}
		_snprintf(g_szDiagDir, sizeof(g_szDiagDir) - 1, "%s\\Diagnostics", szRoot);
		g_szDiagDir[sizeof(g_szDiagDir) - 1] = '\0';
		if (!CreateDirectoryA(g_szDiagDir, NULL) && GetLastError() != ERROR_ALREADY_EXISTS)
		{
			g_szDiagDir[0] = '\0';
			return NULL;
		}
		return g_szDiagDir;
	}

	void appendText(const char* pszPath, const char* pszText)
	{
		HANDLE hFile = CreateFileA(pszPath, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
		if (hFile == INVALID_HANDLE_VALUE)
		{
			return;
		}
		SetFilePointer(hFile, 0, NULL, FILE_END);
		DWORD dwWritten = 0;
		WriteFile(hFile, pszText, (DWORD)strlen(pszText), &dwWritten, NULL);
		CloseHandle(hFile);
	}

	void turnLogPath(char* pszOut, size_t iSize, const char* pszName)
	{
		pszOut[0] = '\0';
		const char* pszDir = diagDirectory();
		if (pszDir != NULL)
		{
			_snprintf(pszOut, iSize - 1, "%s\\%s", pszDir, pszName);
			pszOut[iSize - 1] = '\0';
		}
	}

	void startTurnLog()
	{
		g_bTurnLogStarted = true;
		char szLog[MAX_PATH];
		char szPrev[MAX_PATH];
		turnLogPath(szLog, sizeof(szLog), "turns.log");
		turnLogPath(szPrev, sizeof(szPrev), "turns.prev.log");
		if (szLog[0] == '\0')
		{
			return;
		}
		// Keep exactly one previous session for comparison.
		DeleteFileA(szPrev);
		MoveFileA(szLog, szPrev);

		SYSTEMTIME kTime;
		GetLocalTime(&kTime);
		char szHeader[512];
		_snprintf(szHeader, sizeof(szHeader) - 1,
			"# DowagerMod turn timing log %04d-%02d-%02d %02d:%02d:%02d pid=%lu dll_built=%s %s watchdog_seconds=%d\r\n",
			kTime.wYear, kTime.wMonth, kTime.wDay, kTime.wHour, kTime.wMinute, kTime.wSecond,
			GetCurrentProcessId(), __DATE__, __TIME__, g_iWatchdogSeconds);
		szHeader[sizeof(szHeader) - 1] = '\0';
		appendText(szLog, szHeader);
	}

	void writeHangOrStuckReport(const char* pszKind, const char* pszReason)
	{
		if (InterlockedIncrement(&g_iReportsWritten) > MAX_HANG_REPORTS_PER_PROCESS)
		{
			return;
		}
		char szDumpPath[MAX_PATH];
		unsigned long iError = 0;
		const bool bDump = writeDowagerMiniDump(pszKind, NULL, szDumpPath, sizeof(szDumpPath), iError);
		dllTrace("CRASH", "%s detected: %s; minidump %s %s (error=%lu)", pszKind, pszReason,
			bDump ? "written" : "failed", bDump ? szDumpPath : "", iError);
		diagWriteReport(pszKind, pszReason, bDump ? szDumpPath : NULL);
	}

	DWORD WINAPI watchdogThreadProc(LPVOID)
	{
		// Pin the DLL so it can never be unmapped under this thread.
		char szSelf[MAX_PATH];
		buildDllSidePath(szSelf, sizeof(szSelf), "CvGameCoreDLL.dll");
		LoadLibraryA(szSelf);

		DiagCore::StallDetector kDetector((g_iWatchdogSeconds * 1000) / WATCHDOG_POLL_MS);
		for (;;)
		{
			Sleep(WATCHDOG_POLL_MS);

			if (InterlockedExchange(&g_iPendingReport, 0) != 0)
			{
				writeHangOrStuckReport("AiStuck", g_szPendingReason);
			}

			if (kDetector.poll(g_iBusyDepth > 0, g_kRing.total()))
			{
				char szReason[256];
				_snprintf(szReason, sizeof(szReason) - 1,
					"game thread made no progress inside CvGame::update for %d seconds (turn %d, player %d)",
					g_iWatchdogSeconds, g_iTurn, g_iPlayer);
				szReason[sizeof(szReason) - 1] = '\0';
				writeHangOrStuckReport("Hang", szReason);
			}
		}
	}

	void initWatchdog()
	{
		g_bWatchdogInitialized = true;
		g_dwMainThreadId = GetCurrentThreadId();
		g_iWatchdogSeconds = readWatchdogSeconds();
		if (!g_bStuckLimitsSet)
		{
			for (int iI = 0; iI < MAX_PLAYERS; ++iI)
			{
				g_akStuck[iI].setLimit(AI_STUCK_PASS_LIMIT);
			}
			g_bStuckLimitsSet = true;
		}
		dllTrace("DIAG", "watchdog seconds=%d main_tid=%lu", g_iWatchdogSeconds, g_dwMainThreadId);
		if (g_iWatchdogSeconds > 0)
		{
			DWORD dwThreadId = 0;
			HANDLE hThread = CreateThread(NULL, 64 * 1024, watchdogThreadProc, NULL, 0, &dwThreadId);
			if (hThread != NULL)
			{
				CloseHandle(hThread);
			}
		}
	}

	void maybeRunStallTest()
	{
		if (g_bStallTestDone)
		{
			return;
		}
		g_bStallTestDone = true;
		if (!envOrFlagFile("CIV4_DLL_DIAG_STALL", "CvGameCoreDLL_diag_stall.on"))
		{
			return;
		}
		// Deliberate test hang: no marks for longer than the watchdog timeout.
		const int iSeconds = (g_iWatchdogSeconds > 0 ? g_iWatchdogSeconds : DEFAULT_WATCHDOG_SECONDS) + 10;
		diagMark("diag.stallTest seconds=%d", iSeconds);
		dllTrace("DIAG", "deliberate stall test for %d seconds", iSeconds);
		Sleep((DWORD)iSeconds * 1000);
	}
}

void diagMark(const char* pszFormat, int iA, int iB, int iC)
{
	g_kRing.push(timeGetTime(), g_iTurn, g_iPlayer, pszFormat, iA, iB, iC);
}

void diagCheckFailed(const char* pszFormat, int iA, int iB, int iC)
{
	InterlockedIncrement(&g_iCheckFailures);
	diagMark(pszFormat, iA, iB, iC);
	if (isDllTraceEnabled())
	{
		char szText[256];
		_snprintf(szText, sizeof(szText) - 1, pszFormat, iA, iB, iC);
		szText[sizeof(szText) - 1] = '\0';
		dllTrace("CHECK", "%s", szText);
	}
}

int diagCheckFailureCount()
{
	return (int)g_iCheckFailures;
}

void diagSetPlayerContext(int iPlayer)
{
	g_iPlayer = iPlayer;
}

void diagEnterBusy()
{
	if (!g_bWatchdogInitialized)
	{
		initWatchdog();
	}
	InterlockedIncrement(&g_iBusyDepth);
}

void diagLeaveBusy()
{
	InterlockedDecrement(&g_iBusyDepth);
}

void diagAddPlayerTime(int iPlayer, DiagTimerSlot eSlot, unsigned long ulMs)
{
	if (iPlayer >= 0 && iPlayer < MAX_PLAYERS && eSlot >= 0 && eSlot < NUM_DIAG_TIMERS)
	{
		g_aulPlayerMs[iPlayer][eSlot] += ulMs;
		if (eSlot == DIAG_TIMER_UNIT_AI)
		{
			++g_aiUnitPasses[iPlayer];
		}
	}
}

DiagPlayerTimer::DiagPlayerTimer(int iPlayer, DiagTimerSlot eSlot)
	: m_iPlayer(iPlayer), m_eSlot(eSlot), m_ulStart(timeGetTime())
{
	diagSetPlayerContext(iPlayer);
}

DiagPlayerTimer::~DiagPlayerTimer()
{
	diagAddPlayerTime(m_iPlayer, m_eSlot, timeGetTime() - m_ulStart);
}

void diagOnGameTurnStart(int iEndingTurn)
{
	const unsigned long ulNow = timeGetTime();
	if (!g_bTurnLogStarted)
	{
		startTurnLog();
	}

	char szLog[MAX_PATH];
	turnLogPath(szLog, sizeof(szLog), "turns.log");
	if (szLog[0] != '\0' && g_ulTurnStartTick != 0)
	{
		const LONG iChecks = g_iCheckFailures - g_iCheckFailuresAtTurnStart;
		char szLine[512];
		_snprintf(szLine, sizeof(szLine) - 1, "turn=%d wallMs=%lu checks=%ld marks=%lu\r\n",
			iEndingTurn, ulNow - g_ulTurnStartTick, iChecks, g_kRing.total());
		szLine[sizeof(szLine) - 1] = '\0';
		appendText(szLog, szLine);

		for (int iI = 0; iI < MAX_PLAYERS; ++iI)
		{
			CvPlayer& kPlayer = GET_PLAYER((PlayerTypes)iI);
			if (!kPlayer.isAlive())
			{
				continue;
			}
			_snprintf(szLine, sizeof(szLine) - 1,
				"turn=%d player=%d human=%d cities=%d units=%d doTurnMs=%lu unitAiMs=%lu unitPasses=%d\r\n",
				iEndingTurn, iI, kPlayer.isHuman() ? 1 : 0, kPlayer.getNumCities(), kPlayer.getNumUnits(),
				g_aulPlayerMs[iI][DIAG_TIMER_PLAYER_DO_TURN], g_aulPlayerMs[iI][DIAG_TIMER_UNIT_AI],
				g_aiUnitPasses[iI]);
			szLine[sizeof(szLine) - 1] = '\0';
			appendText(szLog, szLine);
		}
	}

	for (int iI = 0; iI < MAX_PLAYERS; ++iI)
	{
		for (int iJ = 0; iJ < NUM_DIAG_TIMERS; ++iJ)
		{
			g_aulPlayerMs[iI][iJ] = 0;
		}
		g_aiUnitPasses[iI] = 0;
	}
	g_ulTurnStartTick = ulNow;
	g_iCheckFailuresAtTurnStart = g_iCheckFailures;
	g_iTurn = iEndingTurn + 1;
	diagMark("game.turnStart ending=%d", iEndingTurn);

	maybeRunStallTest();
}

void diagNoteAiUnitPass(int iPlayer, bool bStuck)
{
	if (iPlayer < 0 || iPlayer >= MAX_PLAYERS || !g_bStuckLimitsSet)
	{
		return;
	}
	if (g_akStuck[iPlayer].note(bStuck))
	{
		diagCheckFailed("CHECK ai.turnNotEnding player=%d passes=%d", iPlayer, g_akStuck[iPlayer].count(), 0);
		_snprintf(g_szPendingReason, sizeof(g_szPendingReason) - 1,
			"AI player %d still had a ready unit its AI did not move after %d consecutive move passes (turn %d)",
			iPlayer, g_akStuck[iPlayer].count(), g_iTurn);
		g_szPendingReason[sizeof(g_szPendingReason) - 1] = '\0';
		InterlockedExchange(&g_iPendingReport, 1);
	}
}

void diagWriteReport(const char* pszKind, const char* pszReason, const char* pszDumpPath)
{
	const char* pszDir = getDowagerCrashDumpDirectory();
	if (pszDir == NULL || pszDir[0] == '\0')
	{
		return;
	}
	SYSTEMTIME kTime;
	GetLocalTime(&kTime);
	char szPath[MAX_PATH];
	_snprintf(szPath, sizeof(szPath) - 1, "%s\\DowagerMod-%s-%04d%02d%02d-%02d%02d%02d-%03d-pid%lu-flight.txt",
		pszDir, pszKind, kTime.wYear, kTime.wMonth, kTime.wDay, kTime.wHour, kTime.wMinute, kTime.wSecond,
		kTime.wMilliseconds, GetCurrentProcessId());
	szPath[sizeof(szPath) - 1] = '\0';

	HANDLE hFile = CreateFileA(szPath, GENERIC_WRITE, FILE_SHARE_READ, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
	if (hFile == INVALID_HANDLE_VALUE)
	{
		return;
	}

	const unsigned long ulNow = timeGetTime();
	char szLine[640];
	DWORD dwWritten = 0;
	_snprintf(szLine, sizeof(szLine) - 1,
		"DowagerMod %s report\r\nreason: %s\r\ndump: %s\r\ndll_built: %s %s\r\npid: %lu\r\ngame_thread_id: %lu\r\n"
		"turn: %d\r\nplayer: %d\r\nwatchdog_seconds: %d\r\nbusy_depth: %ld\r\ncheck_failures: %ld\r\ntotal_marks: %lu\r\n"
		"\r\nflight recorder (oldest first, ms relative to report time):\r\n",
		pszKind, pszReason != NULL ? pszReason : "", pszDumpPath != NULL ? pszDumpPath : "(none)",
		__DATE__, __TIME__, GetCurrentProcessId(), g_dwMainThreadId, g_iTurn, g_iPlayer, g_iWatchdogSeconds,
		g_iBusyDepth, g_iCheckFailures, g_kRing.total());
	szLine[sizeof(szLine) - 1] = '\0';
	WriteFile(hFile, szLine, (DWORD)strlen(szLine), &dwWritten, NULL);

	const int iSize = g_kRing.size();
	for (int iI = 0; iI < iSize; ++iI)
	{
		const DiagCore::Entry& kEntry = g_kRing.at(iI);
		char szText[256];
		_snprintf(szText, sizeof(szText) - 1, kEntry.pszFormat != NULL ? kEntry.pszFormat : "?", kEntry.iA, kEntry.iB, kEntry.iC);
		szText[sizeof(szText) - 1] = '\0';
		_snprintf(szLine, sizeof(szLine) - 1, "[%+8ldms] T%d P%d %s\r\n",
			(long)(kEntry.ulTick - ulNow), kEntry.iTurn, kEntry.iPlayer, szText);
		szLine[sizeof(szLine) - 1] = '\0';
		WriteFile(hFile, szLine, (DWORD)strlen(szLine), &dwWritten, NULL);
	}
	CloseHandle(hFile);
}
