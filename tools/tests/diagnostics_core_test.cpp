#include "CvDiagnosticsCore.h"
#include <cstdio>
#include <cstring>

static int fail(const char* pszWhat, int iCode)
{
	std::printf("FAIL %s\n", pszWhat);
	return iCode;
}

int main()
{
	int iCases = 0;

	// Ring keeps the newest RING_SIZE records in order and counts every push.
	{
		static DiagCore::Ring kRing;
		if (kRing.size() != 0 || kRing.total() != 0) return fail("empty ring", 10);
		const int iPushes = DiagCore::RING_SIZE + 37;
		for (int i = 0; i < iPushes; ++i)
		{
			kRing.push((unsigned long)i, i / 10, i % 7, "mark %d", i, 0, 0);
		}
		if (kRing.total() != (unsigned long)iPushes) return fail("ring total", 11);
		if (kRing.size() != DiagCore::RING_SIZE) return fail("ring size capped", 12);
		if (kRing.at(0).iA != iPushes - DiagCore::RING_SIZE) return fail("ring oldest", 13);
		if (kRing.at(DiagCore::RING_SIZE - 1).iA != iPushes - 1) return fail("ring newest", 14);
		for (int i = 1; i < kRing.size(); ++i)
		{
			if (kRing.at(i).iA != kRing.at(i - 1).iA + 1) return fail("ring order", 15);
		}
		iCases += 5;
	}

	// Partially filled ring reports only what was pushed.
	{
		static DiagCore::Ring kRing;
		kRing.push(1, 0, 0, "a", 1, 2, 3);
		kRing.push(2, 0, 0, "b", 4, 5, 6);
		if (kRing.size() != 2 || kRing.at(0).iA != 1 || kRing.at(1).iC != 6) return fail("partial ring", 16);
		iCases += 1;
	}

	// Stall detector: fires once after N still polls while busy, never while
	// idle, re-arms only after progress, and is disabled by a zero threshold.
	{
		DiagCore::StallDetector kDetector(3);
		unsigned long ulProgress = 5;
		if (kDetector.poll(true, ulProgress)) return fail("first poll records baseline", 20);
		if (kDetector.poll(true, ulProgress) || kDetector.poll(true, ulProgress)) return fail("fires too early", 21);
		if (!kDetector.poll(true, ulProgress)) return fail("fires at threshold", 22);
		for (int i = 0; i < 10; ++i)
		{
			if (kDetector.poll(true, ulProgress)) return fail("fires only once per stall", 23);
		}
		if (kDetector.poll(true, ++ulProgress)) return fail("progress resets", 24);
		for (int i = 0; i < 2; ++i) kDetector.poll(true, ulProgress);
		if (!kDetector.poll(true, ulProgress)) return fail("re-arms after progress", 25);

		DiagCore::StallDetector kIdle(2);
		for (int i = 0; i < 10; ++i)
		{
			if (kIdle.poll(false, 7)) return fail("idle never stalls", 26);
		}
		if (kIdle.poll(true, 7) || !kIdle.poll(true, 7)) return fail("idle then busy counts from busy", 27);

		DiagCore::StallDetector kOff(0);
		for (int i = 0; i < 10; ++i)
		{
			if (kOff.poll(true, 1)) return fail("disabled detector", 28);
		}
		iCases += 8;
	}

	// Endless-AI-turn counter.
	{
		DiagCore::StuckPassCounter kCounter;
		kCounter.setLimit(3);
		if (kCounter.note(true) || kCounter.note(true)) return fail("stuck too early", 30);
		if (!kCounter.note(true)) return fail("stuck at limit", 31);
		if (kCounter.note(true)) return fail("stuck reported once", 32);
		if (kCounter.note(false) || kCounter.count() != 0) return fail("stuck reset", 33);
		kCounter.note(true); kCounter.note(true);
		if (!kCounter.note(true)) return fail("stuck re-arms", 34);
		DiagCore::StuckPassCounter kOff;
		for (int i = 0; i < 10; ++i)
		{
			if (kOff.note(true)) return fail("zero limit disabled", 35);
		}
		iCases += 6;
	}

	// Timeout parsing.
	{
		struct { const char* pszText; int iExpected; } aCases[] = {
			{ 0, 60 }, { "", 60 }, { "abc", 60 }, { "0", 0 }, { "45", 45 },
			{ "  120 \r\n", 120 }, { "99999", 3600 }, { "-5", 60 }, { "30s", 30 },
		};
		for (int i = 0; i < (int)(sizeof(aCases) / sizeof(aCases[0])); ++i)
		{
			if (DiagCore::parseTimeoutSeconds(aCases[i].pszText, 60) != aCases[i].iExpected)
			{
				std::printf("FAIL parse '%s'\n", aCases[i].pszText ? aCases[i].pszText : "(null)");
				return 40;
			}
			++iCases;
		}
	}

	std::printf("diagnostics core scenarios passed: %d\n", iCases);
	return 0;
}
