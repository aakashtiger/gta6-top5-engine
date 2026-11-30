"""Publishing: rights gate, schedule planning, platform adapters.

Adapters to port from gta6-top5-engine/app/social (youtube.py, instagram.py,
delivery.py already handle OAuth refresh, resumable upload, privacy read-back).
Facebook/X/Reddit/TikTok follow the same Publisher protocol.

The rights gate is not optional. Re-uploading other people's footage without
permission or transformation gets channels struck (Content ID, "reused content"
demonetisation, DMCA). Auto-publish refuses anything that fails it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Protocol

from .models import RightsBasis, Source, Timeline


class PublishError(RuntimeError):
    pass


def rights_gate(tl: Timeline, sources: dict[str, Source], recipe: dict, mode: str | None = None) -> list[str]:
    """Return blocking problems. Empty list = may publish."""
    problems = []
    used = {it.source_id for it in tl.items}
    for sid in used:
        s = sources[sid]
        if s.rights in (RightsBasis.OWN, RightsBasis.LICENSED):
            continue
        if s.rights == RightsBasis.UNKNOWN:
            problems.append(f"{s.title or s.url}: rights unknown; mark own/licensed/transformative")  # EC-RIGHTS-01
        if s.rights == RightsBasis.TRANSFORMATIVE:
            narrated = (mode or recipe["narration"]) in ("between_items", "wall_to_wall") and \
                any(it.narration for it in tl.items if it.source_id == sid)
            if not narrated:
                problems.append(f"{s.title or s.url}: third-party footage with no commentary")       # EC-RIGHTS-02
            share = sum(it.duration for it in tl.items if it.source_id == sid) / max(tl.duration, 1)
            if share > 0.6 and len(used) == 1:
                problems.append(f"{s.title or s.url}: one third-party source is {share:.0%} of video")  # EC-RIGHTS-03
    return problems


def plan_schedule(n: int, platforms: list[str], start: datetime | None = None,
                  slots_utc: tuple[int, ...] = (14, 18, 22), min_gap_hours: float = 4.0) -> list[dict]:
    """Spread n videos over daily slots; never two on the same platform inside min_gap (EC-PUB-03)."""
    start = start or datetime.now(timezone.utc) + timedelta(minutes=30)
    out, t = [], start
    for i in range(n):
        day = t.date()
        cand = [datetime(day.year, day.month, day.day, h, tzinfo=timezone.utc) for h in slots_utc]
        cand += [c + timedelta(days=1) for c in cand]
        slot = next(c for c in cand if c >= t)
        out.append({"index": i, "at": slot.isoformat(), "platforms": list(platforms)})
        t = slot + timedelta(hours=min_gap_hours)
    return out


@dataclass
class PostSpec:
    path: str
    title: str
    description: str
    tags: list[str] = field(default_factory=list)
    publish_at: str | None = None        # ISO; None = now
    privacy: str = "public"
    aspect: str = "9:16"


class Publisher(Protocol):
    platform: str
    def validate(self, spec: PostSpec) -> list[str]: ...
    def upload(self, spec: PostSpec) -> dict: ...


LIMITS = {   # conservative; verify against each platform before launch
    "youtube": {"title": 100, "desc": 5000, "short_max_s": 180},
    "instagram": {"title": 0, "desc": 2200, "reel_max_s": 180},
    "x": {"desc": 280},
    "facebook": {"desc": 63206},
    "reddit": {"title": 300},
    "tiktok": {"desc": 2200},
}


@dataclass
class DryRunPublisher:
    platform: str
    log: list = field(default_factory=list)

    def validate(self, spec: PostSpec) -> list[str]:
        lim, probs = LIMITS.get(self.platform, {}), []
        if lim.get("title") and len(spec.title) > lim["title"]:
            probs.append(f"title over {lim['title']} chars")                                   # EC-PUB-01
        if lim.get("desc") and len(spec.description) > lim["desc"]:
            probs.append(f"description over {lim['desc']} chars")
        if self.platform == "instagram" and spec.aspect != "9:16":
            probs.append("instagram reels must be 9:16")                                        # EC-PUB-02
        return probs

    def upload(self, spec: PostSpec) -> dict:
        probs = self.validate(spec)
        if probs:
            raise PublishError("; ".join(probs))
        rec = {"platform": self.platform, "id": f"dry_{len(self.log)}", "scheduled": spec.publish_at}
        self.log.append(rec)
        return rec
