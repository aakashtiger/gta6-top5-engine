"""What kind of footage is this? Decides HOW moments are found, never WHETHER.

No source type is skipped. A silent gameplay upload, a car review, a cricket
broadcast and a 30-second reel are all valid sources; they just need different
evidence. The profile is measured from the footage itself, with the recipe's
category as a tie-breaker (a crowd-and-commentary track is "sports_broadcast"
in a sports recipe and "stream" in an IRL one).

Profiles
  short_packaged   already a short (reel, Short, TikTok, Twitch clip): use whole, trim dead edges
  talking          one or two people talking, few cuts (podcast, review to camera, explainer)
  narrated_broll   voice-over across many cuts (product roundups, car reviews, documentaries)
  sports_broadcast play-by-play footage, commentary and crowd, often a scoreboard
  gameplay_raw     game footage with little or no speech
  stream           live or recorded stream with a streamer and usually chat
  ambient          little speech and little motion (cooking without voice, scenery, music videos)
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .models import Source, SourceKind

PROFILES = ("short_packaged", "talking", "narrated_broll", "sports_broadcast",
            "gameplay_raw", "stream", "ambient")


@dataclass
class Features:
    duration: float
    speech_ratio: float      # fraction of seconds with words
    cuts_per_min: float
    motion: float            # median per-second motion 0..1
    loud_var: float          # spread of audio excitement (crowds, games are spiky)
    has_chat: bool
    has_ocr_numbers: bool    # persistent digits on screen (scoreboard, HUD)
    vertical: bool
    is_live: bool
    is_short_kind: bool = False   # platform says Short / Reel / clip


def features(src: Source, sig: dict[str, np.ndarray], cuts: list[float]) -> Features:
    d = float(src.duration or 1)
    speech = sig.get("speech_presence")
    motion = sig.get("_motion_raw", sig.get("scene_activity"))
    audio = sig.get("audio_excitement")
    digits = sum(1 for _, txt, _, _ in src.ocr if any(ch.isdigit() for ch in txt))
    w, h = src.meta.get("width") or 16, src.meta.get("height") or 9
    return Features(
        duration=d,
        speech_ratio=float(speech.mean()) if speech is not None and speech.size else 0.0,
        cuts_per_min=len(cuts) / max(d / 60, 1e-6),
        motion=float(np.median(motion)) if motion is not None and motion.size else 0.0,
        loud_var=float(np.percentile(audio, 95)) if audio is not None and audio.size else 0.0,
        has_chat=len(src.chat_times) >= 10,
        has_ocr_numbers=digits >= 5,
        vertical=h > w,
        is_live=src.kind == SourceKind.LIVE,
        is_short_kind=src.kind in (SourceKind.SHORT, SourceKind.CLIP),
    )


def classify(f: Features, category: str = "") -> str:
    if not f.is_live and (f.is_short_kind or f.duration <= 60 or (f.vertical and f.duration <= 180)):
        return "short_packaged"                                   # EC-PROF-01 already a short
    if f.is_live or f.has_chat:
        return "stream"
    if category == "sports" or (f.has_ocr_numbers and f.loud_var > 0.3 and f.speech_ratio > 0.3):
        return "sports_broadcast"
    if f.speech_ratio >= 0.55:
        return "talking" if f.cuts_per_min < 6 else "narrated_broll"
    if f.speech_ratio >= 0.25:
        return "narrated_broll"
    if category == "gaming" or f.motion > 0.04 or f.loud_var > 0.3:
        return "gameplay_raw"                                     # EC-PROF-02 no narrator is fine
    return "ambient"


# Which evidence channels are worth trusting per profile. Multiplies recipe weights.
# 0 = channel meaningless for this footage (e.g. chat on an upload), 1 = as the recipe says.
TRUST: dict[str, dict[str, float]] = {
    "short_packaged":   {"audience_reach": 2.0},
    "talking":          {"audio_excitement": 0.4, "scene_activity": 0.2, "visual_novelty": 0.3},
    "narrated_broll":   {"audio_excitement": 0.3},
    "sports_broadcast": {"speech_presence": 0.3},
    "gameplay_raw":     {"speech_hook": 0.2, "claim": 0.0, "demonstrative": 0.2, "topic_unit": 0.0,
                         "speech_presence": 0.0},
    "stream":           {},
    "ambient":          {"audio_excitement": 0.3, "speech_hook": 0.0, "claim": 0.0, "topic_unit": 0.0},
}


def trust(profile: str) -> dict[str, float]:
    return TRUST.get(profile, {})
