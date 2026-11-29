"""The eyes: watch the whole source and write down what changed.

Ported from gta6-top5-engine (scan.py, SOP 4.2 "Stage 1 — watch the whole
source"): locating is visual, cheap and complete; qualification is frame-level
and only for finalists. The old workflow asked an AI agent to watch a 5 fps
proxy, but the agent's model (DeepSeek) could not see frames, so the most
important step ran blind. Here the watching is done by a vision model reading
timestamped contact sheets that cover the source end to end.

What the watcher writes is the SOP's observation log: "3:33:52 — sideways;
3:33:58 — on its roof and stays there". The thing spotted is a STATE THAT
DIFFERS AT THE END AND STAYS DIFFERENT, of any kind: physical (crash, fall),
social (an NPC or person reacts), systemic (wanted level, score, money),
informational (a detail, a demo, a claim shown on screen).

Accelerators (loudness, chat, comments, heatmap, transcript cues) only decide
the ORDER sheets are watched in when there is a budget. They never decide what
qualifies, and with no budget limit every second is watched.
"""
from __future__ import annotations

import math
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from .models import Source

FONT = Path(__file__).parent / "assets" / "fonts" / "archivo-black.ttf"
CHANGE_TYPES = ("physical", "social", "systemic", "informational", "demo", "claim", "reaction", "score")


@dataclass
class Observation:
    start: float
    end: float
    what_changed: str
    subject: str = ""
    before: str = ""
    after: str = ""
    change: str = "physical"
    confidence: float = 0.5
    sheet: int = -1


@dataclass
class Sheet:
    index: int
    start: float
    end: float
    step: float
    path: str | None = None
    priority: float = 0.0


def plan_sheets(duration: float, hints: np.ndarray | None = None, step: float = 1.0, per_sheet: int = 24,
                budget: int | None = None) -> list[Sheet]:
    """Cover [0, duration] with sheets of `per_sheet` frames, `step` seconds apart.

    budget=None watches everything in order. With a budget, sheets are ordered by
    accelerator hints, but every Nth sheet is reserved for even coverage so quiet
    footage (a calm demo, a silent upload) is still seen (EC-WATCH-01).
    """
    span = step * per_sheet
    n = max(1, math.ceil(duration / span))
    sheets = []
    for i in range(n):
        s, e = i * span, min(duration, (i + 1) * span)
        pr = float(hints[int(s):int(math.ceil(e))].max()) if hints is not None and hints.size > int(s) else 0.0
        sheets.append(Sheet(i, round(s, 2), round(e, 2), step, priority=pr))
    if budget is None or budget >= n:
        return sheets
    k = max(1, budget // 3)                                     # a third of the budget: even spread, end to end
    spread = {int(round(x)) for x in np.linspace(0, n - 1, k)}
    ranked = [s for s in sorted(sheets, key=lambda s: -s.priority) if s.index not in spread]
    chosen = sorted(spread) + [s.index for s in ranked][: budget - len(spread)]
    return sorted((sheets[i] for i in set(chosen)), key=lambda s: -s.priority)


def render_sheet(video: str, sheet: Sheet, out: Path, cols: int = 6, width: int = 256) -> Path:
    """One image: frames left-to-right, top-to-bottom, each stamped with its source time."""
    out.parent.mkdir(parents=True, exist_ok=True)
    n = max(1, round((sheet.end - sheet.start) / sheet.step))
    rows = math.ceil(n / cols)
    stamp = (f"drawtext=fontfile='{FONT.as_posix()}':text='%{{pts\\:hms\\:{sheet.start:.3f}}}':"
             f"x=6:y=6:fontsize=18:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=4")
    vf = f"fps=1/{sheet.step},scale={width}:-2,{stamp},tile={cols}x{rows}:padding=4:color=black"
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{sheet.start:.3f}", "-t",
                        f"{sheet.end - sheet.start:.3f}", "-i", video, "-vf", vf, "-frames:v", "1",
                        "-q:v", "4", str(out)], capture_output=True)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError(f"sheet {sheet.index} failed: {r.stderr.decode()[-300:]}")   # EC-WATCH-02
    sheet.path = str(out)
    return out


WATCH_SYSTEM = """You are watching footage for a video editor, one contact sheet at a time.
Frames run left-to-right, top-to-bottom; each frame is stamped with its time in the source.
Write down every moment where a STATE CHANGES AND STAYS CHANGED: a car ends up on its roof,
a person reacts, a score or counter changes, a product does its job and the result is visible,
something new is revealed or demonstrated. Use plain words for what is visible.
Ignore padding: ordinary driving, walking, menus, loading screens, scenery, idle talk with
nothing shown, camera moves, transitions. If nothing changes on this sheet, return no observations.
Times are seconds in the source (use the stamps). Return ONLY JSON:
{"observations": [{"start": s, "end": s, "subject": "who/what", "before": "state at start",
"after": "state at end", "what_changed": "one plain sentence", "change": "physical|social|systemic|
informational|demo|claim|reaction|score", "confidence": 0-1}]}"""


def sheet_prompt(src: Source, sheet: Sheet, recipe: dict) -> str:
    said = " ".join(w.text for w in src.words if sheet.start <= w.start < sheet.end)
    shown = sorted({t for (tt, t, _, _) in src.ocr if sheet.start <= tt < sheet.end})
    looking = "; ".join(f"{m.get('label', m['id'])}: {m.get('description', '')}"
                        for m in recipe.get("moment_types", []))
    return (f"SOURCE: \"{src.title}\" by {src.creator or 'unknown'} ({src.profile or 'unprofiled'})\n"
            f"SHEET {sheet.index}: {sheet.start:.0f}s to {sheet.end:.0f}s, one frame every {sheet.step:g}s\n"
            f"FORMAT: {recipe.get('label', recipe['id'])}" + (f"\nUSEFUL MOMENTS: {looking}" if looking else "") +
            (f"\nSAID IN THIS SPAN: {said[:600]}" if said else "\nSAID IN THIS SPAN: (nothing)") +
            (f"\nON-SCREEN TEXT: {' | '.join(shown)[:300]}" if shown else ""))


def parse_observations(raw: dict | list, sheet: Sheet) -> list[Observation]:
    """Validate a watcher's output against the sheet it saw (EC-WATCH-03)."""
    items = raw.get("observations", []) if isinstance(raw, dict) else raw
    out = []
    for o in items or []:
        try:
            s, e = float(o["start"]), float(o.get("end", o["start"]))
        except (KeyError, TypeError, ValueError):
            continue
        if e < s:
            s, e = e, s
        tol = sheet.step * 1.5
        if s < sheet.start - tol or s > sheet.end + tol:
            continue                                       # claimed a time it never saw
        what = re.sub(r"\s+", " ", str(o.get("what_changed", ""))).strip()
        if len(what.split()) < 3:
            continue                                       # "crash" is a label, not an observation
        change = str(o.get("change", "physical")).lower()
        out.append(Observation(round(s, 2), round(max(e, s + sheet.step), 2), what,
                               str(o.get("subject", ""))[:80], str(o.get("before", ""))[:160],
                               str(o.get("after", ""))[:160], change if change in CHANGE_TYPES else "physical",
                               float(max(0.0, min(1.0, float(o.get("confidence", 0.5) or 0.5)))), sheet.index))
    return out


def merge(observations: list[Observation], gap: float = 2.0) -> list[Observation]:
    """Join observations of one event split across adjacent sheets (EC-WATCH-04)."""
    obs = sorted(observations, key=lambda o: o.start)
    out: list[Observation] = []
    for o in obs:
        last = out[-1] if out else None
        if last and o.start - last.end <= gap and (o.subject and o.subject.lower() == last.subject.lower()):
            last.end = max(last.end, o.end)
            last.after = o.after or last.after
            last.what_changed = f"{last.what_changed} {o.what_changed}"
            last.confidence = max(last.confidence, o.confidence)
        else:
            out.append(o)
    return out


def to_dicts(obs: list[Observation]) -> list[dict]:
    return [asdict(o) for o in obs]
