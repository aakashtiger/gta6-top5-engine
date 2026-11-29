"""Evidence channels: what is IN the footage, for every kind of content.

signals.py measures intensity (loudness, motion, chat). That suits streams and
sports, and says nothing about a calm car review or a kitchen demo. This module
adds channels that describe content:

  speech   claim      numbers, prices, specs, superlatives: "the cheapest", "0 to 60 in 4 seconds"
           demonstrative  showing something: "look at this", "here's how", "watch"
           price      currency amounts said aloud
           topic      where one subject ends and the next begins (complete thoughts)
  screen   ocr_event  scoreboard or HUD number changed, or an event banner (WICKET, GOAL, WASTED)
           ocr_text   meaningful on-screen text (product names, prices, captions)
  picture  visual_novelty  the picture shows something new (new product, new location, new shot type)
  people   comment_marks   timestamps viewers wrote in comments
           chapters        creator-marked sections
           audience_reach  views on an already-short source
  model    frame_caption   a vision model described a sampled frame (for footage with no words at all)

Every channel is optional and returns zeros when its input is missing, so a
source is never penalised for lacking chat, speech or a scoreboard (EC-EVID-01).
"""
from __future__ import annotations

import math
import re
from collections import Counter

import numpy as np

from .models import Source, Word
from .signals import robust_norm, smooth

STOP = set("""a an the and or but if then so to of in on at for with from by is are was were be been
it its this that these those i you he she we they me him her us them my your our their there here
just like um uh yeah okay ok really very what which who how when where why do does did not no
have has had will would can could should get got go going gonna know think right well also""".split())

CLAIM_RE = re.compile(
    r"(\d|\bbest\b|\bworst\b|\bcheapest\b|\bfastest\b|\bonly\b|\bnever\b|\bmost\b|\bleast\b|"
    r"\bbetter than\b|\bworse than\b|\bfaster\b|\bcheaper\b|\bmistake\b|\bsecret\b|\btruth\b|"
    r"\bactually\b|\bproblem\b|\bverdict\b|\bwould(n't| not)? buy\b|\bworth\b|\bdon'?t buy\b)", re.I)
DEMO_RE = re.compile(r"\b(look at|watch|check (this|it) out|here'?s how|see how|this is the|let me show|"
                     r"you can see|notice|right here|step one|first you)\b", re.I)
PRICE_RE = re.compile(r"([$₹€£]\s?\d|\b\d+(\.\d+)?\s?(dollars|bucks|rupees|rs|euros|pounds|k)\b)", re.I)
EVENT_RE = re.compile(r"\b(wicket|out|six|four|goal|touchdown|dunk|three|ace|knockout|ko|victory|"
                      r"winner|wasted|busted|mission passed|eliminated|headshot|clutch|level up|"
                      r"new record|game over|checkmate)\b", re.I)


def _n(d: float) -> int:
    return int(math.ceil(d)) or 1


def _sentences(words: list[Word], gap: float = 0.6) -> list[list[Word]]:
    out, cur = [], []
    for w in words:
        if cur and (w.start - cur[-1].end > gap or cur[-1].text.rstrip()[-1:] in ".?!"):
            out.append(cur)
            cur = []
        cur.append(w)
    if cur:
        out.append(cur)
    return out


def _paint(arr: np.ndarray, s: float, e: float, v: float) -> None:
    a, b = max(0, int(s)), min(arr.size, int(math.ceil(e)))
    arr[a:b] = np.maximum(arr[a:b], v)


# ------------------------------------------------------------------ speech
def speech_channels(words: list[Word], duration: float) -> dict[str, np.ndarray]:
    n = _n(duration)
    claim, demo, price = (np.zeros(n, np.float32) for _ in range(3))
    for sent in _sentences(words):
        text = " ".join(w.text for w in sent)
        s, e = sent[0].start, sent[-1].end
        c = len(CLAIM_RE.findall(text))
        if c:
            _paint(claim, s, e, min(1.0, 0.4 + 0.2 * c))
        if DEMO_RE.search(text):
            _paint(demo, s, e, 1.0)
        if PRICE_RE.search(text):
            _paint(price, s, e, 1.0)
    return {"claim": claim, "demonstrative": demo, "price": price}


def topic_boundaries(words: list[Word], duration: float, block: float = 20.0) -> list[float]:
    """TextTiling-lite: a boundary where adjacent blocks share few content words."""
    if len(words) < 30:
        return []
    nb = int(duration // block)
    bags = [Counter() for _ in range(max(nb + 1, 1))]
    for w in words:
        tok = re.sub(r"[^a-z0-9']", "", w.text.lower())
        if tok and tok not in STOP and len(tok) > 2:
            bags[min(int(w.start // block), nb)][tok] += 1

    def cos(a: Counter, b: Counter) -> float:
        if not a or not b:
            return 1.0                         # silence is not a topic change
        dot = sum(a[k] * b[k] for k in a)
        return dot / (math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values())))

    def side(i: int, j: int) -> Counter:                 # blocks i..j-1 merged
        out = Counter()
        for k in range(max(0, i), min(len(bags), j)):
            out += bags[k]
        return out

    # similarity across the gap after block i: two blocks on each side
    sims = [cos(side(i - 1, i + 1), side(i + 1, i + 3)) for i in range(len(bags) - 1)]
    if not sims:
        return []
    thresh = min(0.2, float(np.mean(sims) - 0.5 * np.std(sims)))
    out = []
    for i, s in enumerate(sims):
        left = sims[i - 1] if i > 0 else 1
        right = sims[i + 1] if i + 1 < len(sims) else 1
        if s <= thresh and s <= left and s <= right:
            t = (i + 1) * block
            # move to the nearest sentence start
            starts = [sent[0].start for sent in _sentences(words)]
            out.append(min(starts, key=lambda x: abs(x - t)) if starts else t)
    return sorted(set(round(t, 2) for t in out))


def topic_unit(words: list[Word], duration: float, chapters: list[tuple[float, float, str]]) -> tuple[np.ndarray, list[float]]:
    """Marks topic starts (incl. creator chapters). Returned boundaries feed window scoring."""
    n = _n(duration)
    bounds = topic_boundaries(words, duration) + [c[0] for c in chapters]
    arr = np.zeros(n, np.float32)
    for b in bounds:
        _paint(arr, b, b + 3, 1.0)
    return arr, sorted(set(bounds))


# ------------------------------------------------------------------ screen text
def ocr_channels(ocr: list[tuple[float, str, float, float]], duration: float, pos_tol: float = 0.06) -> dict[str, np.ndarray]:
    """Scoreboard/HUD number changes at a stable screen position, event banners, meaningful text."""
    n = _n(duration)
    event, text = np.zeros(n, np.float32), np.zeros(n, np.float32)
    last_num: list[tuple[float, float, str]] = []           # (x, y, digits) seen most recently
    for t, raw, x, y in sorted(ocr):
        txt = raw.strip()
        if not txt:
            continue
        if EVENT_RE.search(txt):
            _paint(event, t - 1, t + 2, 1.0)
        if PRICE_RE.search(txt) or (len(txt) >= 4 and not txt.isdigit()):
            _paint(text, t, t + 1, 0.6 if not PRICE_RE.search(txt) else 1.0)
        digits = re.sub(r"\D", "", txt)
        if digits:
            for i, (px, py, pd) in enumerate(last_num):
                if abs(px - x) < pos_tol and abs(py - y) < pos_tol:
                    if pd != digits:                           # EC-EVID-02 the score changed
                        _paint(event, t - 6, t + 1, 1.0)       # the play happened just before
                    last_num[i] = (x, y, digits)
                    break
            else:
                last_num.append((x, y, digits))
    return {"ocr_event": event, "ocr_text": text}


# ------------------------------------------------------------------ picture
def visual_novelty(hists: np.ndarray, memory_s: int = 20) -> np.ndarray:
    """hists: (seconds, bins) colour histograms. High when the picture differs from the recent past."""
    if hists.size == 0 or len(hists) < 3:
        return np.zeros(len(hists), np.float32)
    out = np.zeros(len(hists), np.float32)
    for i in range(1, len(hists)):
        ref = hists[max(0, i - memory_s):i].mean(axis=0)
        out[i] = 0.5 * np.abs(hists[i] - ref).sum()
    return robust_norm(smooth(out, 3))


# ------------------------------------------------------------------ people
def comment_density(marks: list[tuple[float, float]], duration: float, spread: float = 6.0) -> np.ndarray:
    """Viewers who write '3:41' are pointing at the best moment. Spread back: they cite the payoff."""
    n = _n(duration)
    arr = np.zeros(n, np.float32)
    for t, w in marks:
        if 0 <= t < duration:
            a, b = max(0, int(t - spread)), min(n, int(t + 2))
            arr[a:b] += math.log1p(w)
    return robust_norm(arr) if arr.max() > 0 else arr


TS_RE = re.compile(r"(?<!\d)(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?!\d)")


def parse_comment_marks(comments: list[dict], duration: float) -> list[tuple[float, float]]:
    """yt-dlp comment dicts -> [(seconds, weight)]. Ignores timestamps past the end (EC-EVID-03)."""
    out = []
    for c in comments:
        for h, m, s in TS_RE.findall(c.get("text", "")):
            t = int(h or 0) * 3600 + int(m) * 60 + int(s)
            if t < duration:
                out.append((float(t), float(c.get("like_count") or 0) + 1.0))
    return out


def audience_reach(views: int | None, duration: float) -> np.ndarray:
    v = min(1.0, math.log10(1 + (views or 0)) / 7.0)          # 10M views ~ 1.0
    return np.full(_n(duration), v, np.float32)


def caption_channel(caps: list[tuple[float, str]], duration: float, keywords: list[str]) -> np.ndarray:
    """Frame captions from a vision model, matched against the recipe's moment keywords."""
    n = _n(duration)
    arr = np.zeros(n, np.float32)
    if not keywords:
        return arr
    kw = re.compile("|".join(re.escape(k) for k in keywords), re.I)
    for t, cap in caps:
        if kw.search(cap):
            _paint(arr, t - 1, t + 2, 1.0)
    return arr


# ------------------------------------------------------------------ bundle
def compute(src: Source, duration: float, hists: np.ndarray | None = None,
            caption_keywords: list[str] | None = None) -> tuple[dict[str, np.ndarray], list[float]]:
    ch = speech_channels(src.words, duration)
    topic, bounds = topic_unit(src.words, duration, src.chapters)
    ch["topic_unit"] = topic
    ch.update(ocr_channels(src.ocr, duration))
    ch["visual_novelty"] = visual_novelty(hists) if hists is not None else np.zeros(_n(duration), np.float32)
    ch["comment_marks"] = comment_density(src.comment_marks, duration)
    ch["audience_reach"] = audience_reach(src.view_count, duration) if duration <= 90 else np.zeros(_n(duration), np.float32)
    ch["frame_caption"] = caption_channel(src.frame_captions, duration, caption_keywords or [])
    n = _n(duration)
    return {k: (v[:n] if v.size >= n else np.pad(v, (0, n - v.size))) for k, v in ch.items()}, bounds
