"""Clip a live stream while it runs.

The recorder writes fixed-length segments. Each tick, the session joins the newest
segments into a rolling window, runs the same moment finding as for uploads, and cuts
any complete, strong moment to its own file straight away (segments are deleted as the
buffer rolls, so a clip must be saved when it is found, not later).

Rules
  * a moment whose end is within `tail_guard` seconds of the live edge is left for the
    next tick: its consequence may still be unfolding (EC-LIVE-03)
  * after a clip, nothing overlapping it or within `cooldown` seconds is clipped again
  * the newest segment may still be being written and is never read (EC-LIVE-01)
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import media, moments
from . import profile as prof
from .models import Candidate, Source, SourceKind


@dataclass
class LiveSession:
    project: object                     # pipeline.Project
    work: Path
    title: str = "live"
    creator: str = ""
    rights: object = None
    segment_s: float = 30.0
    buffer_s: float = 300.0
    cooldown: float = 90.0
    min_score: float = 0.45
    tail_guard: float = 3.0
    seen: list[str] = field(default_factory=list)
    offsets: dict[str, float] = field(default_factory=dict)     # segment -> stream time of its start
    stream_t: float = 0.0
    emitted: list[tuple[float, float]] = field(default_factory=list)
    clips: list[dict] = field(default_factory=list)

    def tick(self, segments: list[Path]) -> list[dict]:
        new = [s for s in segments if str(s) not in self.seen]
        if not new:
            return []
        for s in new:
            try:
                d = media.probe(s)["duration"]
            except media.MediaError:
                continue                                         # EC-LIVE-04 unreadable segment (stream hiccup)
            self.offsets[str(s)] = self.stream_t
            self.stream_t += d
            self.seen.append(str(s))
        keep = max(1, int(self.buffer_s // self.segment_s))
        window = [s for s in self.seen[-keep:] if Path(s).exists()]
        if not window:
            return []
        self.work.mkdir(parents=True, exist_ok=True)
        listing = self.work / "window.txt"
        listing.write_text("".join(f"file '{Path(s).resolve().as_posix()}'\n" for s in window))
        joined = self.work / "window.mp4"
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
                            "-c", "copy", str(joined)], capture_output=True)
        if r.returncode != 0:
            return []
        t0 = self.offsets[window[0]]
        dur = media.probe(joined)["duration"]
        src = Source(url=str(joined), local_path=str(joined), duration=dur, title=self.title, creator=self.creator,
                     kind=SourceKind.VOD)
        self.project._cache.pop(src.id, None)
        ch, cuts, topics = self.project.channels(src)
        profile = prof.classify(prof.features(src, ch, cuts), self.project.recipe["category"])
        profile = "stream" if profile == "short_packaged" else profile
        found = moments.find(src, ch, self.project.recipe, cuts, topics, profile, per_source=4)
        out = []
        for c in sorted(found, key=lambda c: -c.score):
            a, b = t0 + c.start, t0 + c.end
            if c.score < self.min_score or c.end > dur - self.tail_guard:
                continue
            if any(a < e + self.cooldown and b > s - self.cooldown for s, e in self.emitted):
                continue                                         # EC-LIVE-05 same event, next tick
            clip = self.work / f"clip_{int(a):06d}.mp4"
            r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{c.start:.3f}", "-t", f"{c.duration:.3f}",
                                "-i", str(joined), "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                                "-c:a", "aac", "-b:a", "160k", str(clip)], capture_output=True)
            if r.returncode != 0 or not clip.exists():
                continue
            self.emitted.append((a, b))
            cs = Source(url=str(clip), local_path=str(clip), duration=c.duration, kind=SourceKind.CLIP,
                        title=f"{self.title} at {int(a // 3600)}:{int(a % 3600 // 60):02d}:{int(a % 60):02d}",
                        creator=self.creator)
            if self.rights is not None:
                cs.rights = self.rights
            cs.meta.update({"live_clip": True, "stream_start": a, "stream_end": b})
            self.project.add_source(cs)
            cand = Candidate(cs.id, 0.0, round(c.duration, 2), peak=c.peak - c.start, score=c.score,
                             moment_type=c.moment_type, origin="live", breakdown=c.breakdown)
            self.project.candidates[cand.id] = cand
            info = {"source_id": cs.id, "candidate_id": cand.id, "stream_time": [round(a, 1), round(b, 1)],
                    "score": c.score, "moment_type": c.moment_type, "file": str(clip)}
            self.clips.append(info)
            out.append(info)
        return out
