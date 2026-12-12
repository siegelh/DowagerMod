"""Pillage chains must never hang the AI.

Royal Canal / Caravan Station pillaged improvements intentionally pillage into
themselves (CvImprovementInfo::resolveCityBuildRules requires it). Any DLL code
that walks ImprovementPillage links in a loop therefore has to stop on a
self-loop; the unguarded walk in CvCityAI::AI_bestPlotBuild froze autoplay at
turn 107 (see docs/AUTOPLAY_TESTING.md).
"""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DLL = ROOT / "third_party/beyond-the-sword-sdk/CvGameCoreDLL"
IMPROVEMENTS = ROOT / ("CoreFiles/Sid Meier's Civilization IV Beyond the Sword/Beyond the Sword/"
                       "Assets/XML/Terrain/CIV4ImprovementInfos.xml")
NS = {"c": "x-schema:CIV4TerrainSchema.xml"}


def _improvements():
    root = ET.parse(IMPROVEMENTS).getroot()
    result = {}
    for node in root.iter():
        if node.tag.endswith("ImprovementInfo") and not node.tag.endswith("ImprovementInfos"):
            def text(tag):
                for child in node:
                    if child.tag.split("}")[-1] == tag:
                        return (child.text or "").strip()
                return ""
            result[text("Type")] = {"pillage": text("ImprovementPillage"), "city_build_pillaged": text("bCityBuildPillaged")}
    return result


def test_only_city_build_pillaged_improvements_pillage_into_themselves():
    improvements = _improvements()
    assert improvements
    for name, info in improvements.items():
        seen = [name]
        current = info["pillage"]
        while current not in ("", "NONE"):
            assert current in improvements, "%s pillages into unknown %s" % (name, current)
            if current in seen:
                cycle = seen[seen.index(current):]
                assert cycle == [current], "pillage cycle longer than a self-loop: %s" % " -> ".join(seen + [current])
                assert improvements[current]["city_build_pillaged"] == "1", (
                    "%s pillages into itself but is not a bCityBuildPillaged improvement" % current)
                break
            seen.append(current)
            current = improvements[current]["pillage"]


def test_dll_pillage_chain_walks_stop_on_self_loops():
    loop_walks = 0
    for path in sorted(DLL.glob("*.cpp")):
        lines = path.read_text(encoding="latin-1").splitlines()
        for index, line in enumerate(lines):
            match = re.match(r"\s*(\w+)\s*=\s*\(ImprovementTypes\).*getImprovementPillage\(\)", line)
            if not match:
                continue
            window = "\n".join(lines[max(0, index - 15):index])
            if not re.search(r"while\s*\(\s*%s\s*!=\s*NO_IMPROVEMENT" % re.escape(match.group(1)), window):
                continue
            loop_walks += 1
            body = "\n".join(lines[max(0, index - 15):index + 1])
            assert "== %s" % match.group(1) in body or "%s ==" % match.group(1) in body, (
                "%s:%d walks a pillage chain without a self-loop guard" % (path.name, index + 1))
    block = (DLL / "CvCityAI.cpp").read_text(encoding="latin-1")
    assert "if (eNextDowngrade == eImprovementDowngrade)" in block
    assert "++iDowngradeSteps > GC.getNumImprovementInfos()" in block
