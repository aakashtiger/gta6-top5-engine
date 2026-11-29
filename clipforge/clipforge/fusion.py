"""Turn signal curves into clip windows a human editor would have chosen.

What makes a clip "crazy good" is mostly boundaries, not detection:
  * it starts on the SETUP, not on the reaction (walk back up the rising edge)
  * it never starts or ends mid-word (snap to word / sentence edges)
  * it holds the CONSEQUENCE after the peak (tail while energy stays high)
  * it lands on a scene cut or a pause when possible
Each rule below is tagged with the edge case it guards (docs/EDGE_CASES.md).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .models import Candidate, Source, Word
from .signals import smooth


@dataclass
class WindowRules:
    clip_min: float
    clip_max: float
    lead: float
    tail: float
    sentence_strict: bool = False

    @classmethod
    def from_recipe(cls, r: dict) -> "WindowRules":
        return cls(r["clip_seconds"]["min"], r["clip_seconds"]["max"], r["lead_seconds"],
                   r["tail_seconds"], r.get("boundary") == "sentence_strict")


# ------------------------------------------------------------------ fuse
def fuse(sig: dict[str, np.ndarray], weights: dict[str, float]) -> tuple[np.ndarray, dict[str, float]]:
    """Weighted mean over signals that actually carry information.

    A missing signal (no chat on a YouTube upload, no heatmap on a fresh video)
    is dropped and the rest are renormalised, so absence never reads as boredom
    (EC-FUSE-02).
    """
    live = {k: v for k, v in sig.items() if not k.startswith("_") and weights.get(k, 0) > 0 and v.max() > 0}
    n = len(next(iter(sig.values())))
    if not live:
        return np.zeros(n, dtype=np.float32), {}
    total = sum(weights[k] for k in live)
    eff = {k: weights[k] / total for k in live}
    fused = sum(eff[k] * live[k] for k in live)
    return smooth(np.asarray(fused, dtype=np.float32), 3), eff


def find_peaks(curve: np.ndarray, min_gap: int, max_peaks: int, floor_pct: float = 75.0) -> list[int]:
    if curve.size == 0 or curve.max() <= 0:
        return []
    floor = max(np.percentile(curve, floor_pct), 0.05)
    order = np.argsort(curve)[::-1]
    taken: list[int] = []
    for i in order:
        if curve[i] < floor and len(taken) > 0:
            break                       # EC-FUSE-01: calm source still yields its best moment
        if all(abs(int(i) - t) >= min_gap for t in taken):
            taken.append(int(i))
        if len(taken) >= max_peaks:
            break
    return taken


# ------------------------------------------------------------------ boundaries
def sentence_starts(words: list[Word], gap: float = 0.35) -> list[float]:
    out = []
    for i, w in enumerate(words):
        prev = words[i - 1] if i else None
        if prev is None or (w.start - prev.end) >= gap or prev.text.rstrip()[-1:] in ".?!":
            out.append(w.start)
    return out


def sentence_ends(words: list[Word], gap: float = 0.35) -> list[float]:
    out = []
    for i, w in enumerate(words):
        nxt = words[i + 1] if i + 1 < len(words) else None
        if nxt is None or (nxt.start - w.end) >= gap or w.text.rstrip()[-1:] in ".?!":
            out.append(w.end)
    return out


def word_at(words: list[Word], t: float) -> Word | None:
    for w in words:
        if w.start < t < w.end:
            return w
    return None


def _nearest(points: list[float], t: float, lo: float, hi: float) -> float | None:
    best = None
    for p in points:
        if lo <= p <= hi and (best is None or abs(p - t) < abs(best - t)):
            best = p
    return best


def snap_window(start: float, end: float, peak: float, words: list[Word], cuts: list[float],
                rules: WindowRules, duration: float) -> tuple[float, float, list[str]]:
    flags: list[str] = []
    s_starts, s_ends = sentence_starts(words), sentence_ends(words)
    latest_start = peak - min(rules.lead, 0.5)          # never snap past the setup of the payoff

    # start: sentence start nearby, else scene cut, else move off any word we land in
    snap = _nearest(s_starts, start, start - 3.0, min(start + 1.5, latest_start))
    if snap is None and not rules.sentence_strict:
        snap = _nearest(cuts, start, start - 0.8, min(start + 0.8, latest_start))
    if snap is not None:
        start = snap
    w = word_at(words, start)
    if w:                                               # EC-CUT-01 mid-word start
        start = w.start
    if rules.sentence_strict and words and start not in s_starts:
        flags.append("not_sentence_start")

    # end: sentence end after the peak, else cut, else extend past the word
    earliest_end = peak + min(rules.tail, 0.5)
    snap = _nearest(s_ends, end, max(end - 1.0, earliest_end), end + 3.0)
    if snap is None and not rules.sentence_strict:
        snap = _nearest(cuts, end, max(end - 0.8, earliest_end), end + 0.8)
    if snap is not None:
        end = snap + 0.15                               # breath after the last word
    w = word_at(words, end)
    if w:                                               # EC-CUT-02 mid-word end
        end = w.end + 0.15

    # EC-CUT-06 snapping shrank the clip under the format minimum: grow to the
    # next sentence end (or previous sentence start), never into a word.
    if end - start < rules.clip_min * 0.97:
        need_end = start + rules.clip_min
        nxt = next((p for p in s_ends if p >= need_end), None)
        if nxt is not None and nxt + 0.15 - start <= rules.clip_max:
            end = nxt + 0.15
        else:
            prv = next((p for p in reversed(s_starts) if p <= end - rules.clip_min), None)
            start = prv if prv is not None else end - rules.clip_min
            if word_at(words, end):
                end = word_at(words, end).end + 0.15
    start, end = max(0.0, start), min(duration, end)    # EC-CUT-03 clamp to media
    return round(start, 2), round(end, 2), flags


def build_window(curve: np.ndarray, peak: int, rules: WindowRules, duration: float) -> tuple[float, float]:
    """Rising edge back to the setup, energy tail forward to the consequence."""
    pv = curve[peak]
    max_setup = rules.clip_max * 0.65
    i = peak
    while i > 0 and peak - i < max_setup and curve[i - 1] <= curve[i] + 0.02 and curve[i - 1] > 0.35 * pv:
        i -= 1
    start = min(float(i), peak - rules.lead) - rules.lead * 0.5
    j = peak
    while j < len(curve) - 1 and j - peak < rules.clip_max * 0.5 and curve[j + 1] > 0.5 * pv:
        j += 1
    end = max(float(j) + 1.0, peak + 1.0 + rules.tail)

    # enforce length; grow toward setup first (context beats tail) EC-CUT-04
    length = end - start
    if length < rules.clip_min:
        need = rules.clip_min - length
        start -= need * 0.65
        end += need * 0.35
    if end - start > rules.clip_max:
        start = max(start, end - rules.clip_max)
        if start > peak - rules.lead:                   # trimmed into the setup: trim tail instead
            start = peak - rules.lead
            end = start + rules.clip_max
    if start < 0:
        end, start = min(duration, end - start), 0.0
    if end > duration:
        start, end = max(0.0, start - (end - duration)), duration
    return start, end


def window_score(curve: np.ndarray, sig: dict[str, np.ndarray], eff: dict[str, float],
                 start: float, end: float, peak: int) -> tuple[float, dict[str, float], list[str]]:
    a, b = int(start), max(int(start) + 1, int(np.ceil(end)))
    seg = curve[a:b]
    flags: list[str] = []
    if seg.size == 0:
        return 0.0, {}, ["empty"]
    q = max(1, seg.size // 4)
    arc = float(np.clip(seg[-2 * q:].mean() - seg[:q].mean(), -1, 1))   # rises toward payoff
    silence = sig.get("_silence")
    dead = float(silence[a:b].mean()) if silence is not None and silence.size else 0.0
    score = 0.5 * float(curve[peak]) + 0.3 * float(seg.mean()) + 0.2 * max(arc, 0)
    if dead > 0.35:                                     # EC-SIG-04 dead air
        score *= 0.6
        flags.append("dead_air")
    breakdown = {k: round(float(sig[k][a:b].max()) * w, 4) for k, w in eff.items()}
    return round(score, 4), breakdown, flags


# ------------------------------------------------------------------ public
def candidates_for_source(src: Source, sig: dict[str, np.ndarray], recipe: dict,
                          cuts: list[float] | None = None, max_peaks: int = 20) -> list[Candidate]:
    rules = WindowRules.from_recipe(recipe)
    curve, eff = fuse(sig, recipe["signals"])
    duration = float(src.duration or len(curve))
    if duration < rules.clip_min * 0.5:                 # EC-SRC-01 source shorter than a clip
        return [Candidate(src.id, 0.0, duration, duration / 2, score=0.1, flags=["source_too_short"])]
    gap = max(3, int(rules.clip_min))
    out = []
    for p in find_peaks(curve, gap, max_peaks):
        s, e = build_window(curve, p, rules, duration)
        s, e, f1 = snap_window(s, e, float(p), src.words, cuts or [], rules, duration)
        if e - s > rules.clip_max * 1.25:               # snapping drifted too far: re-clamp
            e = s + rules.clip_max
        score, breakdown, f2 = window_score(curve, sig, eff, s, e, p)
        text = " ".join(w.text for w in src.words if w.start >= s and w.end <= e)
        out.append(Candidate(src.id, s, e, float(p), score, breakdown=breakdown, transcript=text, flags=f1 + f2))
    return sorted(out, key=lambda c: c.score, reverse=True)


def iou(a: Candidate, b: Candidate) -> float:
    if a.source_id != b.source_id:
        return 0.0
    inter = max(0.0, min(a.end, b.end) - max(a.start, b.start))
    union = max(a.end, b.end) - min(a.start, b.start)
    return inter / union if union > 0 else 0.0


def select(cands: list[Candidate], sources: dict[str, Source], k: int, recipe: dict,
           score_key=lambda c: c.score) -> list[Candidate]:
    """Greedy pick with overlap suppression + per-source / per-creator caps (EC-SEL-*)."""
    max_src = recipe["sources"]["max_per_source"]
    max_creator = recipe["sources"]["max_per_creator"]
    picked: list[Candidate] = []
    per_src: dict[str, int] = {}
    per_creator: dict[str, int] = {}
    for c in sorted(cands, key=score_key, reverse=True):
        if any(iou(c, p) > 0.2 for p in picked):
            continue
        creator = (sources.get(c.source_id).creator if sources.get(c.source_id) else "").strip().lower()
        if per_src.get(c.source_id, 0) >= max_src:
            continue
        if creator and per_creator.get(creator, 0) >= max_creator:
            continue
        picked.append(c)
        per_src[c.source_id] = per_src.get(c.source_id, 0) + 1
        if creator:
            per_creator[creator] = per_creator.get(creator, 0) + 1
        if len(picked) >= k:
            break
    return picked


def order_items(items: list[Candidate], order: str, key=lambda c: c.score) -> list[Candidate]:
    if order == "chronological":
        return sorted(items, key=lambda c: (c.source_id, c.start))
    ranked = sorted(items, key=key)                    # ascending
    if order == "ascending_best_last":
        return ranked
    if order == "best_first_and_last" and len(ranked) >= 3:
        best, second = ranked[-1], ranked[-2]
        middle = ranked[:-2]
        return [second, *middle, best]                 # strong open, strongest close
    return list(reversed(ranked))                       # score_desc
