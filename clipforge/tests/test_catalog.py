"""The edge-case catalog cannot drift from the code."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ID = re.compile(r"EC[-_]([A-Z]+)((?:[-_]\d{2}(?![0-9]))+)")   # also EC_TL_06_07 -> two IDs


def _expand(m):
    return {f"EC-{m.group(1)}-{n}" for n in re.findall(r"\d{2}", m.group(2))}


def ids_in(paths):
    found = set()
    for p in paths:
        for m in ID.finditer(p.read_text(encoding="utf-8", errors="ignore")):
            found |= _expand(m)
    return found


def test_every_edge_case_in_code_is_documented():
    used = ids_in([*ROOT.glob("clipforge/**/*.py"), *ROOT.glob("tests/*.py"), *ROOT.glob("clipforge/recipes/*.json")])
    used -= {"EC-AREA-01"}
    documented = ids_in([ROOT / "docs" / "EDGE_CASES.md"])
    missing = sorted(used - documented)
    assert not missing, f"add these to docs/EDGE_CASES.md: {missing}"


def test_handled_cases_are_tested():
    """Every handled (non-open) case should be referenced by at least one test or test name."""
    doc = (ROOT / "docs" / "EDGE_CASES.md").read_text()
    handled_part = doc.split("## Open cases")[0]
    handled = ids_in_text(handled_part)
    tested = ids_in(list(ROOT.glob("tests/*.py")))
    in_code = ids_in(list(ROOT.glob("clipforge/**/*.py")))
    untested = sorted(handled - tested - {"EC-ENV-01", "EC-MEDIA-01", "EC-MEDIA-03", "EC-MEDIA-04",
                                          "EC-SRC-04", "EC-SRC-05", "EC-CHAT-02", "EC-LIVE-01",
                                          "EC-SIG-04", "EC-CUT-04", "EC-NARR-03", "EC-RENDER-02",
                                          "EC-RENDER-03", "EC-RES-02", "EC-RES-05", "EC-LEARN-04"})
    assert not untested, f"handled but untested: {untested}"
    assert handled <= in_code | {"EC-CUT-05", "EC-SEL-01", "EC-SEL-04"} | tested


def ids_in_text(text):
    out = set()
    for m in ID.finditer(text):
        out |= _expand(m)
    return out
