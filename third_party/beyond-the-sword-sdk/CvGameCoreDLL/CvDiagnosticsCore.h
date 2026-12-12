#pragma once

#ifndef CV_DIAGNOSTICS_CORE_H
#define CV_DIAGNOSTICS_CORE_H

// Pure diagnostics logic with no Civ4 or Windows dependencies, so it can be
// compiled both into the VC7.1 game DLL and into the native test harness
// (tools/tests/diagnostics_core_test.cpp).

namespace DiagCore
{
	// One flight-recorder record. pszFormat is a string literal with up to three
	// %d placeholders that is only formatted when the recorder is written out.
	struct Entry
	{
		unsigned long ulTick;
		int iTurn;
		int iPlayer;
		const char* pszFormat;
		int iA;
		int iB;
		int iC;
	};

	enum { RING_SIZE = 1024 }; // must be a power of two

	// Fixed-size in-memory ring. Written only by the game thread; read only by
	// the crash filter or watchdog while the game thread is stopped or stuck.
	class Ring
	{
	public:
		Ring() : m_ulNext(0) {}

		void push(unsigned long ulTick, int iTurn, int iPlayer, const char* pszFormat, int iA, int iB, int iC)
		{
			Entry& kEntry = m_aEntries[m_ulNext & (RING_SIZE - 1)];
			kEntry.ulTick = ulTick;
			kEntry.iTurn = iTurn;
			kEntry.iPlayer = iPlayer;
			kEntry.pszFormat = pszFormat;
			kEntry.iA = iA;
			kEntry.iB = iB;
			kEntry.iC = iC;
			++m_ulNext;
		}

		// Total records ever pushed; doubles as the watchdog progress counter.
		unsigned long total() const { return m_ulNext; }

		int size() const
		{
			return (m_ulNext < (unsigned long)RING_SIZE) ? (int)m_ulNext : (int)RING_SIZE;
		}

		// i = 0 is the oldest retained record, size() - 1 the newest.
		const Entry& at(int i) const
		{
			const unsigned long ulFirst = m_ulNext - (unsigned long)size();
			return m_aEntries[(ulFirst + (unsigned long)i) & (RING_SIZE - 1)];
		}

	private:
		Entry m_aEntries[RING_SIZE];
		volatile unsigned long m_ulNext;
	};

	// Decides when the game thread counts as stalled. The watchdog calls poll()
	// once per fixed interval, so the threshold is a count of real polls rather
	// than wall-clock time; time spent with the machine asleep never counts.
	// poll() returns true exactly once per stall and re-arms after progress.
	class StallDetector
	{
	public:
		explicit StallDetector(int iPollsToStall)
			: m_iPollsToStall(iPollsToStall), m_iStillPolls(0), m_ulLastProgress(0), m_bReported(false) {}

		bool poll(bool bBusy, unsigned long ulProgress)
		{
			if (m_iPollsToStall <= 0)
			{
				return false;
			}
			if (!bBusy || ulProgress != m_ulLastProgress)
			{
				m_ulLastProgress = ulProgress;
				m_iStillPolls = 0;
				m_bReported = false;
				return false;
			}
			++m_iStillPolls;
			if (!m_bReported && m_iStillPolls >= m_iPollsToStall)
			{
				m_bReported = true;
				return true;
			}
			return false;
		}

		int stillPolls() const { return m_iStillPolls; }

	private:
		int m_iPollsToStall;
		int m_iStillPolls;
		unsigned long m_ulLastProgress;
		bool m_bReported;
	};

	// Tracks an AI player whose units keep reporting "ready" across consecutive
	// updateMoves passes: the classic endless AI turn, where CvGame::update keeps
	// returning (so the stall watchdog never fires) but the turn never ends.
	// note() returns true exactly once when iLimit consecutive stuck passes are
	// reached; any non-stuck pass resets it.
	class StuckPassCounter
	{
	public:
		StuckPassCounter() : m_iLimit(0), m_iCount(0), m_bReported(false) {}
		explicit StuckPassCounter(int iLimit) : m_iLimit(iLimit), m_iCount(0), m_bReported(false) {}

		void setLimit(int iLimit) { m_iLimit = iLimit; }

		bool note(bool bStuck)
		{
			if (!bStuck)
			{
				m_iCount = 0;
				m_bReported = false;
				return false;
			}
			++m_iCount;
			if (!m_bReported && m_iLimit > 0 && m_iCount >= m_iLimit)
			{
				m_bReported = true;
				return true;
			}
			return false;
		}

		int count() const { return m_iCount; }

	private:
		int m_iLimit;
		int m_iCount;
		bool m_bReported;
	};

	// Parses the watchdog timeout setting ("60", " 120 ", "0" disables). Returns
	// iDefault for missing/invalid text and clamps to [0, 3600] seconds.
	inline int parseTimeoutSeconds(const char* pszText, int iDefault)
	{
		if (pszText == 0)
		{
			return iDefault;
		}
		while (*pszText == ' ' || *pszText == '\t' || *pszText == '\r' || *pszText == '\n')
		{
			++pszText;
		}
		if (*pszText < '0' || *pszText > '9')
		{
			return iDefault;
		}
		int iValue = 0;
		while (*pszText >= '0' && *pszText <= '9')
		{
			iValue = iValue * 10 + (*pszText - '0');
			if (iValue > 3600)
			{
				return 3600;
			}
			++pszText;
		}
		return iValue;
	}
}

#endif
