"""Event anatomy and cut boundaries, ported from gta6-top5-engine.

SOP 6, event definition:
    Source = the upload/stream.  Event = one thing that happens, with a beginning
    and a consequence.  Moment = the edited clip built from one event.
    Every event has onset (normal state), action, response, settle (the state after).
    event_key names the EVENT, not the file ("npc-carjack-fight").

SOP 7, cut boundaries:
    start: 1.0-2.0 s of pre-roll before the act, never mid-word or mid-motion
    end:   hold the response 1.5-3.0 s after it lands, end on a stable frame
"""
from __future__ import annotations

import re

from .models import Candidate, Source
from .moments import Beats
from .watch import Observation

PREROLL = (1.0, 2.0)
HOLD = (1.5, 3.0)


def event_key(obs: Observation) -> str:
    """Names the event, not the file: subject + what changed (SOP 6)."""
    words = re.findall(r"[a-z0-9]+", f"{obs.subject} {obs.what_changed}".lower())
    stop = {"the", "a", "an", "and", "of", "to", "in", "on", "is", "it", "his", "her", "their", "then", "with"}
    core = [w for w in words if w not in stop][:5]
    return "-".join(core) or "event"


def anatomy(obs: Observation) -> dict:
    """onset/action/response/settle in source time. The watcher gives a span; the action
    sits ~60% through it, the response at its end (the 'after' state)."""
    span = max(obs.end - obs.start, 0.5)
    return {"onset": obs.start, "action": round(obs.start + 0.6 * span, 2), "response": obs.end,
            "settle": round(obs.end + 0.5, 2), "before": obs.before, "after": obs.after,
            "observation": obs.what_changed, "change": obs.change}


def window(obs: Observation, recipe: dict, duration: float, bt: Beats | None) -> tuple[float, float, list[str]]:
    lead = max(PREROLL[0], min(PREROLL[1], recipe.get("lead_seconds", 1.5)))
    hold = max(HOLD[0], min(HOLD[1], recipe.get("tail_seconds", 1.5) + 0.5))
    a = anatomy(obs)
    s, e = a["onset"] - lead, a["settle"] + hold
    lo, hi = recipe["clip_seconds"]["min"], recipe["clip_seconds"]["max"]
    flags: list[str] = []
    if e - s < lo:                                     # grow toward the setup first (65/35)
        need = lo - (e - s)
        s, e = s - 0.65 * need, e + 0.35 * need
    if e - s > hi:                                     # EC-EVENT-01 event longer than the format
        e = s + hi
        if e < a["response"]:
            flags.append("response_outside_cut")
    s, e = max(0.0, s), min(duration, e)
    if bt:
        # snap outward to clean boundaries: start earlier (never later) and end later (never sooner),
        # within 1.5 s, so pre-roll and hold are only ever lengthened (EC-EVENT-02)
        earlier = [b for b in bt.good_start if s - 1.5 <= b <= s]
        later = [b for b in bt.good_end if e <= b <= e + 1.5]
        if earlier:
            s = max(earlier)
        if later:
            e = min(later)
    return round(s, 2), round(e, 2), flags


def to_candidate(src: Source, obs: Observation, recipe: dict, bt: Beats | None) -> Candidate:
    duration = float(src.duration or obs.end + 5)
    s, e, flags = window(obs, recipe, duration, bt)
    a = anatomy(obs)
    text = " ".join(w.text for w in src.words if w.start >= s and w.end <= e)
    return Candidate(src.id, s, e, peak=a["action"], score=round(0.45 + 0.4 * obs.confidence, 4),
                     moment_type=obs.change, origin="watch", transcript=text, flags=flags,
                     judge={"happening": a, "event_key": event_key(obs)})
