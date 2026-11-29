"""Find moments for ANY kind of footage.

    1. Beats      cut the source into atomic units at sentence edges, shot cuts,
                  topic changes, chapters and pauses. Footage with no speech is
                  cut at shots plus a 2 s grid inside long shots.
    2. Windows    every run of whole beats that fits the format's clip length.
                  Windows are clean by construction: they can only start and end
                  on a beat boundary, so never mid-word.
    3. Score      each window against each MOMENT TYPE the recipe defines, using
                  only the evidence channels that matter for that type and that
                  this source actually has, scaled by how much the source's
                  profile can be trusted on each channel.
    4. Storyboard a compact, timecoded description of the whole source that an
                  LLM (the server's, or the user's own via MCP) reads to pick
                  moments the heuristics cannot see. Its picks join the pool.

Excitement, chat and heatmaps are just channels here. A kitchen demo scores on
"demonstrative + product text + visual novelty"; a cricket broadcast on
"scoreboard change + crowd + commentary"; a podcast on "claim + complete topic";
silent gameplay on "game events + motion + game audio".
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import profile as prof
from .fusion import iou, sentence_ends, sentence_starts, word_at
from .models import Candidate, Source

# ------------------------------------------------------------------ moment types
DEFAULT_TYPES: dict[str, list[dict]] = {
    # used when a recipe defines no moment_types; keyed by archetype
    "talking_clip": [{"id": "complete_thought", "shape": "hook_early",
                      "weights": {"claim": 1.2, "speech_hook": 0.8, "topic_unit": 1.0, "heatmap": 1.2,
                                  "comment_marks": 1.2, "audio_excitement": 0.3},
                      "require_any": ["claim", "speech_hook", "heatmap", "comment_marks"]}],
    "explainer": [{"id": "explained_passage", "shape": "any",
                   "weights": {"speech_presence": 1.0, "demonstrative": 1.0, "claim": 0.6, "visual_novelty": 0.5}}],
}
GENERIC_HIGHLIGHT = {"id": "highlight", "shape": "payoff_late",
                     "weights": {"audio_excitement": 1.0, "scene_activity": 0.6, "heatmap": 1.2, "chat_velocity": 1.0,
                                 "comment_marks": 1.2, "speech_hook": 0.6, "ocr_event": 1.2, "visual_novelty": 0.4}}


# Optional by design (gta6-top5-engine SOP 4.2: "accelerators, never required"):
# their absence must not lower confidence. Everything else is content evidence.
ACCELERATORS = {"heatmap", "comment_marks", "chat_velocity", "audience_reach", "frame_caption"}


def coverage(mt: dict, avail: set[str]) -> float:
    """Share of a type's CONTENT evidence this source can actually provide (EC-MOM-09)."""
    content = {k: w for k, w in mt["weights"].items() if k not in ACCELERATORS and w > 0}
    if not content:
        return 1.0
    return sum(w for k, w in content.items() if k in avail) / sum(content.values())


def moment_types(recipe: dict) -> list[dict]:
    if recipe.get("moment_types"):
        return recipe["moment_types"]
    return DEFAULT_TYPES.get(recipe["archetype"], [GENERIC_HIGHLIGHT])


# ------------------------------------------------------------------ beats
@dataclass
class Beats:
    bounds: list[float]          # sorted, includes 0 and duration
    good_start: set[float]       # sentence/topic/chapter starts and cuts in silence
    good_end: set[float]


def beats(src: Source, duration: float, cuts: list[float], topic_bounds: list[float],
          silence: np.ndarray | None = None, grid: float = 2.0) -> Beats:
    words = src.words
    s_starts, s_ends = sentence_starts(words), sentence_ends(words)
    pts = {0.0, round(duration, 2)}
    starts, ends = {0.0}, {round(duration, 2)}
    for t in s_starts:
        pts.add(round(t, 2)); starts.add(round(t, 2))
    for t in s_ends:
        e = round(min(duration, t + 0.15), 2)
        pts.add(e); ends.add(e)
    for t in list(cuts) + list(topic_bounds) + [c[0] for c in src.chapters]:
        if 0 < t < duration and not word_at(words, t):
            pts.add(round(t, 2)); starts.add(round(t, 2)); ends.add(round(t, 2))
    # long stretches without boundaries (silent gameplay, b-roll): add a grid, skipping words
    ordered = sorted(pts)
    for a, b in zip(ordered, ordered[1:]):
        t = a + grid
        while t < b - grid / 2:
            if not word_at(words, t):
                r = round(t, 2)
                pts.add(r)
                quiet = silence is None or (int(t) < silence.size and silence[int(t)] > 0.5) or not words
                if quiet or not any(w.start <= t <= w.end + 0.6 for w in words):
                    starts.add(r); ends.add(r)
            t += grid
    return Beats(sorted(pts), starts, ends)


# ------------------------------------------------------------------ scoring
def _window_strength(ch: np.ndarray, a: int, b: int) -> float:
    seg = ch[a:b]
    if seg.size == 0:
        return 0.0
    return float(0.6 * seg.max() + 0.4 * seg.mean())


def _shape_bonus(curve: np.ndarray, a: int, b: int, shape: str) -> float:
    seg = curve[a:b]
    if seg.size < 4 or seg.max() <= 0:
        return 0.0
    q = max(1, seg.size // 4)
    if shape == "payoff_late":        # build toward the payoff, keep the consequence
        peak_pos = int(np.argmax(seg)) / seg.size
        return float(0.5 * (0.3 <= peak_pos <= 0.85) + 0.5 * max(0, seg[-2 * q:].mean() - seg[:q].mean()))
    if shape == "hook_early":         # talking: strongest line in the first quarter
        return float(seg[:q].max() >= 0.8 * seg.max())
    return 0.0


def score_windows(src: Source, ch: dict[str, np.ndarray], bt: Beats, recipe: dict,
                  profile_name: str, topic_bounds: list[float]) -> list[Candidate]:
    clip_min, clip_max = recipe["clip_seconds"]["min"], recipe["clip_seconds"]["max"]
    trust = prof.trust(profile_name)
    silence = ch.get("_silence")
    bounds = bt.bounds
    out: list[Candidate] = []
    types = moment_types(recipe)
    avail = {k for k, v in ch.items() if not k.startswith("_") and v.size and v.max() > 0}
    starts = [t for t in bounds if t in bt.good_start]
    ends_sorted = sorted(t for t in bounds if t in bt.good_end)
    # cap the work on very long sources: thin start points evenly (EC-MOM-04)
    if len(starts) > 4000:
        step = math.ceil(len(starts) / 4000)
        starts = starts[::step]
    # EC-MOM-08 continuity (gta6-top5-engine SOP 7: "start at the decision", "hold the response"):
    # a clip must not start right after, or end right before, a beat carrying a moment's
    # DEFINING evidence. Defining = any type's require_any, else its two heaviest channels.
    key_ch: set[str] = set()
    for mt in types:
        req = [k for k in mt.get("require_any", []) if k in avail]
        heavy = sorted((k for k in mt["weights"] if k in avail), key=lambda k: -mt["weights"][k])[:2]
        key_ch |= set(req or heavy)

    def cut_into(a: int, b: int) -> float:
        if not key_ch:
            return 0.0
        before = max((float(ch[k][max(0, a - 2):a].max()) if a > 0 else 0.0) for k in key_ch)
        after = max((float(ch[k][b:b + 2].max()) if b < ch[k].size else 0.0) for k in key_ch)
        return 0.5 * (before >= 0.6) + 0.5 * (after >= 0.6)

    for mt in types:
        w_eff = {}
        for k, w in mt["weights"].items():
            if k in avail and w > 0:
                w_eff[k] = w * trust.get(k, 1.0)
        w_eff = {k: v for k, v in w_eff.items() if v > 0}
        if not w_eff:
            continue                                        # EC-MOM-01 source has none of this type's evidence
        total = sum(w_eff.values())
        curve = sum(ch[k] * (w / total) for k, w in w_eff.items())
        confidence = math.sqrt(coverage(mt, avail))
        required = [r for r in mt.get("require_any", []) if r in ch]
        for s in starts:
            lo, hi = s + clip_min, s + clip_max
            for e in ends_sorted:
                if e < lo:
                    continue
                if e > hi:
                    break
                a, b = int(s), max(int(s) + 1, int(math.ceil(e)))
                parts = {k: _window_strength(ch[k], a, b) for k in w_eff}
                type_score = confidence * sum(parts[k] * w_eff[k] for k in parts) / total
                if required and max(_window_strength(ch[r], a, b) for r in required) < 0.3:
                    type_score *= 0.3                       # EC-MOM-02 missing the defining evidence
                structure = 0.0
                structure += 0.25 * (s in bt.good_start) + 0.25 * (e in bt.good_end)
                structure += 0.5 * _shape_bonus(curve, a, b, mt.get("shape", "any"))
                if topic_bounds:
                    # EC-MOM-03 one clip = one subject, for every moment type
                    crosses = any(s + 3 < tb < e - 3 for tb in topic_bounds)
                    structure -= 0.5 * crosses
                    if mt.get("shape") == "hook_early":
                        near_start = any(abs(tb - s) <= 3 for tb in topic_bounds) or s == 0
                        structure += 0.4 * near_start
                structure -= 0.5 * cut_into(a, b)
                dead = float(silence[a:b].mean()) if silence is not None and silence.size else 0.0
                motionless = "scene_activity" in ch and _window_strength(ch["scene_activity"], a, b) < 0.05
                penalty = 0.5 if dead > 0.5 and motionless else 1.0
                score = (0.75 * type_score + 0.25 * max(-0.5, min(structure, 1.0))) * penalty
                out.append(Candidate(src.id, round(s, 2), round(e, 2), peak=float(a + int(np.argmax(curve[a:b]))),
                                     score=round(score, 4), moment_type=mt["id"],
                                     breakdown={k: round(v * w_eff[k] / total, 4) for k, v in parts.items()}))
    return out


def suppress(cands: list[Candidate], per_source: int, overlap: float = 0.3) -> list[Candidate]:
    kept: list[Candidate] = []
    for c in sorted(cands, key=lambda x: x.score, reverse=True):
        if any(iou(c, k) > overlap for k in kept):
            continue
        kept.append(c)
        if len(kept) >= per_source:
            break
    return kept


def whole_short(src: Source, ch: dict[str, np.ndarray], duration: float, recipe: dict) -> Candidate:
    """Already-short sources: use the whole thing minus dead edges (EC-PROF-01)."""
    silence = ch.get("_silence")
    motion = ch.get("_motion_raw", ch.get("scene_activity"))   # raw: smoothing bleeds cuts into dead seconds
    n = int(math.ceil(duration))

    def alive(i):
        return not (silence is not None and i < silence.size and silence[i] > 0.5
                    and (motion is None or i >= motion.size or motion[i] < 0.01))
    s = 0
    while s < n - 1 and not alive(s):
        s += 1
    e = n
    while e > s + 1 and not alive(e - 1):
        e -= 1
    w = word_at(src.words, float(s))
    start = w.start if w else float(s)
    w = word_at(src.words, float(e))
    end = min(duration, w.end + 0.15 if w else float(e))
    reach = float(ch.get("audience_reach", np.zeros(1)).max())
    text = " ".join(x.text for x in src.words if x.start >= start and x.end <= end)
    # the action point is where picture and sound actually peak, not the midpoint
    a, b = int(start), max(int(start) + 1, int(math.ceil(end)))
    act = np.zeros(b - a, np.float32)
    for k in ("_motion_raw", "audio_excitement", "ocr_event"):
        if k in ch and ch[k].size >= b:
            seg = ch[k][a:b]
            act = np.maximum(act, seg / (seg.max() or 1))
    peak = float(a + int(np.argmax(act))) if act.max() > 0 else (start + end) / 2
    return Candidate(src.id, round(start, 2), round(end, 2), peak=peak, score=round(0.4 + 0.6 * reach, 4),
                     moment_type="whole_short", origin="whole_short", transcript=text,
                     breakdown={"audience_reach": reach})


def find(src: Source, ch: dict[str, np.ndarray], recipe: dict, cuts: list[float],
         topic_bounds: list[float], profile_name: str, per_source: int = 12) -> list[Candidate]:
    duration = float(src.duration or len(next(iter(ch.values()))))
    clip_min, clip_max = recipe["clip_seconds"]["min"], recipe["clip_seconds"]["max"]
    whole: list[Candidate] = []
    if profile_name == "short_packaged":
        c = whole_short(src, ch, duration, recipe)
        if c.duration <= clip_max * 1.25:
            whole = [c]                                   # fits the format: offer it whole
        if duration < clip_min * 1.5:
            return whole or [c]
        # EC-PROF-03 a short longer than this format's clips: also search inside it
    if duration < clip_min * 0.5:
        return [Candidate(src.id, 0.0, duration, duration / 2, score=0.1, flags=["source_too_short"])]  # EC-SRC-01
    bt = beats(src, duration, cuts, topic_bounds, ch.get("_silence"))
    cands = suppress(whole + score_windows(src, ch, bt, recipe, profile_name, topic_bounds), per_source)
    for c in cands:
        c.transcript = " ".join(w.text for w in src.words if w.start >= c.start and w.end <= c.end)
    return cands


# ------------------------------------------------------------------ storyboard (LLM understanding)
def storyboard(src: Source, ch: dict[str, np.ndarray], row_s: float = 8.0, max_rows: int = 400) -> str:
    """Timecoded rows of what is said, shown on screen, seen, heard and pointed at by viewers."""
    duration = float(src.duration or 0)
    rows, t = [], 0.0
    if duration / row_s > max_rows:
        row_s = duration / max_rows                       # EC-MOM-05 keep long streams inside context
    while t < duration:
        e = min(duration, t + row_s)
        a, b = int(t), max(int(t) + 1, int(math.ceil(e)))
        said = " ".join(w.text for w in src.words if t <= w.start < e)
        shown = " | ".join(sorted({txt for (tt, txt, _, _) in src.ocr if t <= tt < e}))[:120]
        seen = "; ".join(c for (tt, c) in src.frame_captions if t <= tt < e)[:160]
        tags = []
        for k, label in (("audio_excitement", "loud"), ("scene_activity", "action"), ("visual_novelty", "new picture"),
                         ("chat_velocity", "chat spike"), ("heatmap", "most replayed"), ("comment_marks", "viewers cite"),
                         ("ocr_event", "score/event change")):
            if k in ch and ch[k][a:b].size and ch[k][a:b].max() > 0.6:
                tags.append(label)
        parts = [f"[{_tc(t)}-{_tc(e)}]"]
        if said:
            parts.append(f"SAID: {said[:220]}")
        if shown:
            parts.append(f"SCREEN: {shown}")
        if seen:
            parts.append(f"SEEN: {seen}")
        if tags:
            parts.append("SIGNALS: " + ", ".join(tags))
        if len(parts) == 1:
            parts.append("(no speech, nothing notable)")
        rows.append(" ".join(parts))
        t = e
    return "\n".join(rows)


def _tc(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:04.1f}"


STORYBOARD_SYSTEM = """You are a senior video editor scanning a source for clips. You get a
timecoded storyboard (what is said, on-screen text, what frames show, signal tags) and the
format's moment types. Pick the best spans. A span must contain the whole moment: setup,
the moment itself, and its result or the end of the thought. Respect clip length limits.
Return ONLY JSON: {"picks": [{"start": seconds, "end": seconds, "moment_type": "...", "why": "one sentence"}]}"""


def storyboard_prompt(src: Source, ch: dict[str, np.ndarray], recipe: dict, k: int) -> tuple[str, str]:
    types = "\n".join(f"- {m['id']}: {m.get('description', m['id'])}" for m in moment_types(recipe))
    user = (f"FORMAT: {recipe.get('label', recipe['id'])}\nCLIP LENGTH: {recipe['clip_seconds']['min']}-"
            f"{recipe['clip_seconds']['max']} s\nMOMENT TYPES:\n{types}\nPICK UP TO: {k}\n"
            f"SOURCE: \"{src.title}\" by {src.creator} ({src.profile})\n\nSTORYBOARD:\n{storyboard(src, ch)}")
    return STORYBOARD_SYSTEM, user


def picks_to_candidates(src: Source, picks: list[dict], recipe: dict, bt: Beats) -> list[Candidate]:
    """Snap LLM picks to the nearest clean beat boundaries; drop impossible ones (EC-MOM-06)."""
    duration = float(src.duration or 0)
    starts, ends = sorted(bt.good_start), sorted(bt.good_end)
    lo, hi = recipe["clip_seconds"]["min"], recipe["clip_seconds"]["max"]
    out = []
    for p in picks:
        try:
            s, e = float(p["start"]), float(p["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (0 <= s < e <= duration + 1):
            continue
        s2 = min(starts, key=lambda x: abs(x - s)) if starts else s
        e2 = min((x for x in ends if x > s2), key=lambda x: abs(x - e), default=min(e, duration))
        if not (lo * 0.8 <= e2 - s2 <= hi * 1.25):
            continue
        text = " ".join(w.text for w in src.words if w.start >= s2 and w.end <= e2)
        out.append(Candidate(src.id, round(s2, 2), round(e2, 2), peak=(s2 + e2) / 2, score=0.5,
                             moment_type=str(p.get("moment_type", "")), origin="storyboard", transcript=text,
                             judge={"storyboard_why": p.get("why", "")}))
    return out
