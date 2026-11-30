"""Core data model. Everything the pipeline passes around lives here.

Plain dataclasses, JSON round-trippable via to_dict/from_dict, so a project can
be persisted, sent over MCP, or diffed in a test without an ORM.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from enum import Enum
from typing import Any
import uuid


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


class Platform(str, Enum):
    YOUTUBE = "youtube"
    TWITCH = "twitch"
    KICK = "kick"
    INSTAGRAM = "instagram"
    FACEBOOK = "facebook"
    X = "x"
    REDDIT = "reddit"
    TIKTOK = "tiktok"
    LOCAL = "local"
    UNKNOWN = "unknown"


class SourceKind(str, Enum):
    VOD = "vod"          # finished upload, any length
    SHORT = "short"      # already short-form (<= ~3 min)
    LIVE = "live"        # currently live; clipped from a rolling buffer
    CLIP = "clip"        # platform-native clip (Twitch clip, etc.)


class RightsBasis(str, Enum):
    """Why we believe we may republish this footage. Checked before publish (EC-RIGHTS-*)."""
    OWN = "own"                      # user's own channel / upload
    LICENSED = "licensed"            # user attests permission from the creator
    TRANSFORMATIVE = "transformative"  # third-party, used with commentary/narration
    UNKNOWN = "unknown"


class NarrationMode(str, Enum):
    NONE = "none"                    # native audio only
    HOOK_ONLY = "hook_only"          # one spoken line at the open
    BETWEEN_ITEMS = "between_items"  # short intro line per item, native audio for payoff
    WALL_TO_WALL = "wall_to_wall"    # narrator speaks over everything (explainers)


@dataclass
class Word:
    start: float
    end: float
    text: str


@dataclass
class Source:
    url: str
    platform: Platform = Platform.UNKNOWN
    kind: SourceKind = SourceKind.VOD
    id: str = field(default_factory=lambda: new_id("src"))
    title: str = ""
    creator: str = ""
    published_at: str | None = None
    duration: float | None = None
    view_count: int | None = None
    local_path: str | None = None
    rights: RightsBasis = RightsBasis.UNKNOWN
    # [(start, end, value 0..1)] from YouTube "most replayed"
    heatmap: list[tuple[float, float, float]] = field(default_factory=list)
    # chat message timestamps (seconds from source start)
    chat_times: list[float] = field(default_factory=list)
    words: list[Word] = field(default_factory=list)
    # [(t, text, x_center 0..1, y_center 0..1)] on-screen text from OCR (scoreboards, prices, kill feeds)
    ocr: list[tuple[float, str, float, float]] = field(default_factory=list)
    # [(t, weight)] timestamps viewers wrote in comments ("2:34 lol"), weight = likes + 1
    comment_marks: list[tuple[float, float]] = field(default_factory=list)
    # [(start, end, title)] creator chapters
    chapters: list[tuple[float, float, str]] = field(default_factory=list)
    # [(t, caption)] what a vision model saw in sampled frames
    frame_captions: list[tuple[float, str]] = field(default_factory=list)
    profile: str = ""        # set by profile.classify (talking, gameplay_raw, sports_broadcast ...)
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Candidate:
    """One potential clip window inside one source."""
    source_id: str
    start: float
    end: float
    peak: float
    score: float = 0.0
    id: str = field(default_factory=lambda: new_id("cand"))
    breakdown: dict[str, float] = field(default_factory=dict)  # per-signal contribution
    transcript: str = ""
    flags: list[str] = field(default_factory=list)              # e.g. "mid_word_start"
    judge: dict[str, Any] = field(default_factory=dict)         # LLM verdict
    moment_type: str = ""                                       # which recipe moment type it matched
    origin: str = "evidence"                                    # evidence | storyboard | whole_short

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass
class TimelineItem:
    candidate_id: str
    source_id: str
    start: float
    end: float
    id: str = field(default_factory=lambda: new_id("item"))
    label: str = ""                      # e.g. "#3" or "Thing 2"
    narration: str = ""                  # text spoken over/before this item
    narration_audio: str | None = None   # rendered TTS path
    native_gain: float = 1.0             # 0 mutes source audio
    captions: bool = True
    locked: bool = False                 # user pinned; auto-tuning won't replace it
    voice: str = ""                      # per-clip voice override ("" = project voice)
    narration_by: str = ""               # "user" when the person wrote it: never regenerated
    flags: list[str] = field(default_factory=list)

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass
class Timeline:
    recipe_id: str
    items: list[TimelineItem] = field(default_factory=list)
    hook: str = ""
    title: str = ""
    description: str = ""
    hashtags: list[str] = field(default_factory=list)
    # peak-first cold open: {"source_id", "candidate_id", "start", "end"} or None
    cold_open: dict | None = None
    cold_open_audio: str | None = None
    version: int = 1
    history: list[dict[str, Any]] = field(default_factory=list)  # applied edit ops

    @property
    def duration(self) -> float:
        co = (self.cold_open["end"] - self.cold_open["start"]) if self.cold_open else 0.0
        return co + sum(i.duration for i in self.items)


@dataclass
class PerformanceRecord:
    """Metrics for one published video, joined back to what we made."""
    project_id: str
    platform: str
    video_id: str
    recipe_id: str
    views: int = 0
    likes: int = 0
    comments: int = 0
    shares: int = 0
    avg_view_seconds: float = 0.0
    duration: float = 0.0
    # retention[i] = fraction of viewers still watching at i/len * duration
    retention: list[float] = field(default_factory=list)
    hours_since_publish: float = 0.0
    features: dict[str, Any] = field(default_factory=dict)  # snapshot of choices at render time


# ---------------------------------------------------------------- serialisation
def to_dict(obj: Any) -> Any:
    if hasattr(obj, "__dataclass_fields__"):
        return {k: to_dict(v) for k, v in asdict(obj).items()}
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, (list, tuple)):
        return [to_dict(v) for v in obj]
    if isinstance(obj, dict):
        return {k: to_dict(v) for k, v in obj.items()}
    return obj


def from_dict(cls: type, data: dict[str, Any]):
    """Shallow typed loader for the dataclasses above (enums + nested lists)."""
    kwargs = {}
    hints = {f.name: f for f in fields(cls)}
    for k, v in data.items():
        if k not in hints:
            continue
        t = str(hints[k].type)
        if t.startswith("Platform"):
            v = Platform(v)
        elif t.startswith("SourceKind"):
            v = SourceKind(v)
        elif t.startswith("RightsBasis"):
            v = RightsBasis(v)
        elif "list[Word]" in t:
            v = [Word(**w) for w in v]
        elif "list[TimelineItem]" in t:
            v = [from_dict(TimelineItem, i) for i in v]
        elif "list[tuple" in t:
            v = [tuple(x) for x in v]
        kwargs[k] = v
    return cls(**kwargs)
