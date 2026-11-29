"""Per-second signal curves. Each returns np.ndarray of length ceil(duration), 0..1.

Why this file exists: the old engine asked an LLM to pick moments from titles and
transcripts. An LLM reading text cannot hear a crowd erupt or see a car flip.
These curves are cheap, deterministic, and find *where* something happened;
the LLM judge (judge.py) only decides *whether it is good*, on a short list.

Every signal is relative to its own local baseline, never absolute:
a streamer who is always loud is not always exciting (EC-SIG-02).
"""
from __future__ import annotations

import re

import numpy as np

from .models import Source, Word

EPS = 1e-9


def robust_norm(x: np.ndarray, cap: float = 4.0) -> np.ndarray:
    """(x - median) / MAD, clipped to [0, cap], scaled to 0..1. Flat input -> zeros."""
    if x.size == 0:
        return x.astype(np.float32)
    med = np.median(x)
    mad = np.median(np.abs(x - med)) * 1.4826
    if mad < EPS:
        spread = x.max() - med
        if spread < EPS:
            return np.zeros_like(x, dtype=np.float32)       # EC-SIG-01 flat signal
        mad = spread / cap
    return (np.clip((x - med) / mad, 0, cap) / cap).astype(np.float32)


def rolling_median(x: np.ndarray, win: int) -> np.ndarray:
    if x.size == 0:
        return x
    win = max(1, min(win, x.size))
    pad = win // 2
    xp = np.pad(x, (pad, win - pad - 1), mode="edge")
    view = np.lib.stride_tricks.sliding_window_view(xp, win)
    return np.median(view, axis=1)


def smooth(x: np.ndarray, k: int = 3) -> np.ndarray:
    if x.size == 0 or k <= 1:
        return x
    ker = np.ones(k) / k
    return np.convolve(x, ker, mode="same").astype(np.float32)


def fit(x: np.ndarray, n: int) -> np.ndarray:
    out = np.zeros(n, dtype=np.float32)
    m = min(n, x.size)
    out[:m] = x[:m]
    return out


# ------------------------------------------------------------------ audio
def audio_excitement(pcm: np.ndarray, sr: int, duration: float, baseline_s: int = 45) -> np.ndarray:
    """Loudness above the local baseline + sudden onsets. Catches shouts, crowd, explosions."""
    n = int(np.ceil(duration)) or 1
    if pcm.size < sr // 2:
        return np.zeros(n, dtype=np.float32)                 # EC-MEDIA-02 no audio
    hop = sr // 2                                            # 0.5 s frames
    frames = pcm[: (pcm.size // hop) * hop].reshape(-1, hop)
    rms_db = 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1)) + 1e-6)
    silent = rms_db < -55
    base = rolling_median(rms_db, baseline_s * 2)
    # Physical units, not MAD-normalised: tiny ripples in steady noise must stay ~0
    # (EC-SIG-02). +12 dB over the local baseline saturates at 1.0.
    lift = np.clip(rms_db - base - 3.0, 0, None) / 12.0
    onset = np.clip(np.diff(rms_db, prepend=rms_db[0]) - 3.0, 0, None) / 12.0
    raw = np.clip(lift + 0.5 * onset, 0, 1)
    raw[silent] = 0
    per_sec = raw[: (raw.size // 2) * 2].reshape(-1, 2).max(axis=1) if raw.size >= 2 else raw
    return fit(per_sec.astype(np.float32), n)


def silence_mask(pcm: np.ndarray, sr: int, duration: float, thresh_db: float = -50) -> np.ndarray:
    n = int(np.ceil(duration)) or 1
    if pcm.size < sr:
        return np.ones(n, dtype=bool)
    frames = pcm[: (pcm.size // sr) * sr].reshape(-1, sr)
    db = 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1)) + 1e-6)
    m = np.ones(n, dtype=bool)
    m[: db.size] = db < thresh_db
    return m


# ------------------------------------------------------------------ visual
def scene_activity(motion: np.ndarray, cuts: list[float], duration: float) -> np.ndarray:
    n = int(np.ceil(duration)) or 1
    cut_density = np.zeros(n, dtype=np.float32)
    for c in cuts:
        i = int(c)
        if 0 <= i < n:
            cut_density[i] += 1
    cut_density = smooth(cut_density, 5)
    return fit(robust_norm(fit(motion, n) + 0.3 * cut_density), n)


# ------------------------------------------------------------------ audience
def heatmap_series(heatmap: list[tuple[float, float, float]], duration: float) -> np.ndarray:
    """YouTube 'most replayed'. Already crowd-sourced interest, so trust it highly."""
    n = int(np.ceil(duration)) or 1
    out = np.zeros(n, dtype=np.float32)
    if not heatmap:
        return out
    for s, e, v in heatmap:
        a, b = int(max(0, s)), int(min(n, np.ceil(e)))
        out[a:b] = np.maximum(out[a:b], v)
    # heatmap is relative already, but sharpen: only peaks above the typical level matter
    return robust_norm(out) if out.max() > 0 else out


def chat_velocity(times: list[float], duration: float, lag_s: float = 5.0) -> np.ndarray:
    """Chat messages/s vs local baseline, shifted earlier by the typical reaction lag.

    Chat reacts *after* the moment (EC-SIG-03). Without the shift, windows end up
    starting on the reaction and miss the setup.
    """
    n = int(np.ceil(duration)) or 1
    if len(times) < 10:
        return np.zeros(n, dtype=np.float32)
    counts = np.bincount(np.clip(np.array(times, dtype=float), 0, n - 1).astype(int), minlength=n)[:n]
    counts = smooth(counts.astype(np.float32), 5)
    base = rolling_median(counts, 120)
    rel = counts / (base + 1.0)
    shift = int(round(lag_s))
    if shift > 0:
        rel = np.concatenate([rel[shift:], np.zeros(shift, dtype=np.float32)])
    return robust_norm(rel)


# ------------------------------------------------------------------ speech
HOOK_PATTERNS = [
    r"\bno way\b", r"\boh my god\b", r"\bomg\b", r"\bwhat the\b", r"\bwtf\b", r"\bholy\b",
    r"\blet'?s go+\b", r"\binsane\b", r"\bcrazy\b", r"\bbro\b", r"\bwait\b", r"\blook at\b",
    r"\bnobody\b", r"\bthe truth\b", r"\bsecret\b", r"\bnever\b", r"\bmistake\b", r"\bhere'?s why\b",
    r"\bhaha+\b", r"\blol\b", r"\[laughter\]", r"\[laughs\]", r"\[applause\]", r"!",
]
_HOOK_RE = re.compile("|".join(HOOK_PATTERNS), re.IGNORECASE)


def speech_hook(words: list[Word], duration: float) -> np.ndarray:
    """Hooky language + speech-rate spikes. Text-only, so it is a hint, not a verdict."""
    n = int(np.ceil(duration)) or 1
    hits = np.zeros(n, dtype=np.float32)
    rate = np.zeros(n, dtype=np.float32)
    for w in words:
        i = int(w.start)
        if 0 <= i < n:
            rate[i] += 1
            if _HOOK_RE.search(w.text):
                hits[i] += 1
    if not words:
        return hits
    rate_lift = np.clip(rate - rolling_median(rate, 60), 0, None)
    return robust_norm(smooth(hits, 3) * 2 + rate_lift * 0.5)


def speech_presence(words: list[Word], duration: float) -> np.ndarray:
    n = int(np.ceil(duration)) or 1
    cov = np.zeros(n, dtype=np.float32)
    for w in words:
        a, b = int(w.start), int(np.ceil(w.end))
        cov[max(0, a):min(n, b)] = 1.0
    return cov


# ------------------------------------------------------------------ bundle
def compute_all(src: Source, pcm: np.ndarray | None, sr: int, motion: np.ndarray | None,
                cuts: list[float] | None, chat_lag_s: float = 5.0) -> dict[str, np.ndarray]:
    d = float(src.duration or 0)
    if d <= 0:
        raise ValueError(f"source {src.id} has no duration")   # EC-MEDIA-03
    pcm = pcm if pcm is not None else np.zeros(0, dtype=np.float32)
    return {
        "audio_excitement": audio_excitement(pcm, sr, d),
        "scene_activity": scene_activity(motion if motion is not None else np.zeros(0), cuts or [], d),
        "heatmap": heatmap_series(src.heatmap, d),
        "chat_velocity": chat_velocity(src.chat_times, d, chat_lag_s),
        "speech_hook": speech_hook(src.words, d),
        "speech_presence": speech_presence(src.words, d),
        "_silence": silence_mask(pcm, sr, d).astype(np.float32),
    }
