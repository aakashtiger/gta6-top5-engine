"""Get footage + side signals from any platform yt-dlp supports.

Key choices
  * Metadata first, media second. yt-dlp's info dict carries YouTube's
    "most replayed" heatmap and lets us pull live-chat / Twitch rechat replays
    without downloading the video.
  * Analyse on a low-res proxy (360p) and only fetch full quality for the
    sections that make the final cut (download_ranges). A 6 h stream does not
    need a 6 h 1080p download.
  * Live: record rolling segments; the pipeline analyses the tail of the buffer.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path
from urllib.parse import urlparse

from .models import Platform, Source, SourceKind, Word

HOSTS = {
    "youtube.com": Platform.YOUTUBE, "youtu.be": Platform.YOUTUBE, "m.youtube.com": Platform.YOUTUBE,
    "twitch.tv": Platform.TWITCH, "clips.twitch.tv": Platform.TWITCH, "kick.com": Platform.KICK,
    "instagram.com": Platform.INSTAGRAM, "facebook.com": Platform.FACEBOOK, "fb.watch": Platform.FACEBOOK,
    "x.com": Platform.X, "twitter.com": Platform.X, "reddit.com": Platform.REDDIT,
    "v.redd.it": Platform.REDDIT, "tiktok.com": Platform.TIKTOK,
}


class IngestError(RuntimeError):
    pass


def detect_platform(url: str) -> Platform:
    if not re.match(r"^https?://", url or ""):
        if url and Path(url).exists():
            return Platform.LOCAL
        raise IngestError(f"not a URL or file: {url!r}")                      # EC-SRC-02
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    for h, p in HOSTS.items():
        if host == h or host.endswith("." + h):
            return p
    return Platform.UNKNOWN


def guess_kind(url: str, info: dict | None = None) -> SourceKind:
    if info:
        if info.get("is_live") or info.get("live_status") == "is_live":
            return SourceKind.LIVE
        if "clip" in (info.get("extractor_key") or "").lower():
            return SourceKind.CLIP
        if (info.get("duration") or 0) and info["duration"] <= 180:
            return SourceKind.SHORT
    if "/shorts/" in url or "/reel" in url:
        return SourceKind.SHORT
    if "clips.twitch.tv" in url or "/clip/" in url:
        return SourceKind.CLIP
    return SourceKind.VOD


def _ydl(opts: dict):
    import yt_dlp
    base = {"quiet": True, "no_warnings": True, "noplaylist": True, "socket_timeout": 30}
    return yt_dlp.YoutubeDL({**base, **opts})


def source_from_info(url: str, info: dict) -> Source:
    hm = [(float(h["start_time"]), float(h["end_time"]), float(h["value"]))
          for h in (info.get("heatmap") or []) if "value" in h]
    ts = info.get("timestamp")
    if ts is None:
        ts = info.get("release_timestamp")         # EC-SRC-06 timestamp 0 is valid, don't use `or`
    return Source(
        url=url, platform=detect_platform(url), kind=guess_kind(url, info),
        title=info.get("title") or "", creator=info.get("uploader") or info.get("channel") or "",
        published_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts)) if ts is not None else None,
        duration=float(info["duration"]) if info.get("duration") else None,
        view_count=info.get("view_count"), heatmap=hm,
        meta={"extractor": info.get("extractor_key"), "width": info.get("width"),
              "height": info.get("height"), "has_chat": "live_chat" in (info.get("subtitles") or {})
              or "rechat" in (info.get("subtitles") or {})})


def fetch_info(url: str, cookies: str | None = None) -> Source:
    opts = {"skip_download": True}
    if cookies:
        opts["cookiefile"] = cookies           # EC-SRC-04 login-walled IG/FB/X need user cookies
    try:
        with _ydl(opts) as y:
            info = y.extract_info(url, download=False)
    except Exception as e:
        raise IngestError(f"metadata failed for {url}: {e}") from e           # EC-SRC-03 private/removed
    if info.get("_type") == "playlist":
        raise IngestError("playlist/channel URL: expand with discover.expand_channel first")  # EC-SRC-05
    return source_from_info(url, info)


def download(src: Source, out_dir: Path, height: int = 360, sections: list[tuple[float, float]] | None = None,
             cookies: str | None = None) -> Path:
    """Proxy download for analysis (height=360) or high-quality sections for render."""
    out_dir.mkdir(parents=True, exist_ok=True)
    tmpl = str(out_dir / f"{src.id}_{height}p%(section_start)s.%(ext)s") if sections else \
        str(out_dir / f"{src.id}_{height}p.%(ext)s")
    opts = {"format": f"bv*[height<={height}]+ba/b[height<={height}]/b", "outtmpl": tmpl,
            "merge_output_format": "mp4", "concurrent_fragment_downloads": 4}
    if cookies:
        opts["cookiefile"] = cookies
    if sections:
        from yt_dlp.utils import download_range_func
        opts["download_ranges"] = download_range_func(None, [(max(0, s - 2), e + 2) for s, e in sections])
        opts["force_keyframes_at_cuts"] = True
    with _ydl(opts) as y:
        y.download([src.url])
    files = sorted(out_dir.glob(f"{src.id}_{height}p*.mp4"))
    if not files:
        raise IngestError(f"download produced no file for {src.url}")
    if not sections:
        src.local_path = str(files[0])
    return files[0]


# ------------------------------------------------------------------ evidence enrichment
def chapters_from_info(info: dict) -> list[tuple[float, float, str]]:
    return [(float(c.get("start_time", 0)), float(c.get("end_time", 0)), str(c.get("title", "")))
            for c in (info.get("chapters") or []) if c.get("end_time")]


def enrich(src: Source, out_dir: Path, cookies: str | None = None, comments: int = 200,
           whisper_max_s: float = 3 * 3600) -> dict:
    """Fetch everything that describes the source WITHOUT the video: captions, chapters, comments.

    Returns what was found and what was not, so a missing transcript is a recorded
    fact rather than a silent hole (gta6-top5-engine scan.py: "absence recorded").
    Every part is best-effort: one failing never blocks the others (EC-ENRICH-01).
    """
    from . import evidence as ev
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {"transcript": "absent", "chapters": 0, "comment_marks": 0, "errors": []}
    info: dict = {}
    if src.platform != Platform.LOCAL:
        opts = {"skip_download": True, "writesubtitles": True, "writeautomaticsub": True,
                "subtitlesformat": "json3", "subtitleslangs": ["en.*", "en", "-live_chat"],
                "outtmpl": str(out_dir / f"{src.id}_subs.%(ext)s"), "getcomments": comments > 0,
                "extractor_args": {"youtube": {"max_comments": [str(comments), "all", "0", "0"],
                                               "comment_sort": ["top"]}}}
        if cookies:
            opts["cookiefile"] = cookies
        try:
            with _ydl(opts) as y:
                info = y.extract_info(src.url, download=True) or {}
        except Exception as e:
            report["errors"].append(f"metadata: {str(e)[:160]}")
        for f in sorted(out_dir.glob(f"{src.id}_subs*.json3")):
            try:
                words = parse_json3(f)
            except Exception as e:
                report["errors"].append(f"captions: {str(e)[:120]}")
                continue
            if len(words) > 5:
                src.words, report["transcript"] = words, "platform_captions"
                break
        src.chapters = chapters_from_info(info) or src.chapters
        report["chapters"] = len(src.chapters)
        if src.duration and info.get("comments"):
            src.comment_marks = ev.parse_comment_marks(info["comments"], float(src.duration))
            report["comment_marks"] = len(src.comment_marks)
    if not src.words and src.local_path and (src.duration or 0) <= whisper_max_s:
        try:
            src.words = transcribe(Path(src.local_path))
            report["transcript"] = "local_whisper" if src.words else "no_speech"
        except ImportError:
            report["transcript"] = "absent (install faster-whisper for local transcripts)"   # EC-ENRICH-02
        except Exception as e:
            report["errors"].append(f"whisper: {str(e)[:160]}")
    src.meta["evidence"] = report
    return report


def fetch_section(src: Source, start: float, end: float, out_dir: Path, height: int = 1080,
                  cookies: str | None = None, pad: float = 2.0) -> dict:
    """Full-quality copy of one stretch (SOP 4.4: the finalist is the only 1080p fetch).

    Returns {"path", "t0", "start", "end"} where t0 is the source time of the file's first frame.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    a, b = max(0.0, start - pad), end + pad
    tag = f"{src.id}_hq_{int(a * 10)}_{int(b * 10)}"
    done = sorted(out_dir.glob(tag + ".*"))
    if done:
        return {"path": str(done[0]), "t0": a, "start": a, "end": b}
    from yt_dlp.utils import download_range_func
    opts = {"format": f"bv*[height<={height}]+ba/b[height<={height}]/b", "outtmpl": str(out_dir / (tag + ".%(ext)s")),
            "merge_output_format": "mp4", "download_ranges": download_range_func(None, [(a, b)]),
            "force_keyframes_at_cuts": True}
    if cookies:
        opts["cookiefile"] = cookies
    with _ydl(opts) as y:
        y.download([src.url])
    files = sorted(out_dir.glob(tag + ".*"))
    if not files:
        raise IngestError(f"full-quality section failed for {src.url}")                 # EC-HQ-01
    return {"path": str(files[0]), "t0": a, "start": a, "end": b}


# ------------------------------------------------------------------ chat replay
def parse_youtube_live_chat(path: Path) -> list[float]:
    """yt-dlp 'live_chat' subtitle: JSON lines with videoOffsetTimeMsec."""
    out = []
    for line in Path(path).read_text(encoding="utf-8", errors="ignore").splitlines():
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue                                                           # EC-CHAT-01 partial lines
        ms = d.get("replayChatItemAction", {}).get("videoOffsetTimeMsec")
        if ms is not None:
            out.append(int(ms) / 1000.0)
    return sorted(out)


def parse_twitch_rechat(path: Path) -> list[float]:
    data = json.loads(Path(path).read_text(encoding="utf-8", errors="ignore") or "[]")
    comments = data.get("comments", data) if isinstance(data, dict) else data
    return sorted(float(c.get("content_offset_seconds", 0)) for c in comments if isinstance(c, dict))


def fetch_chat(src: Source, out_dir: Path) -> list[float]:
    lang = "live_chat" if src.platform == Platform.YOUTUBE else "rechat"
    opts = {"skip_download": True, "writesubtitles": True, "subtitleslangs": [lang],
            "outtmpl": str(out_dir / f"{src.id}_chat.%(ext)s")}
    try:
        with _ydl(opts) as y:
            y.download([src.url])
    except Exception:
        return []                                                              # EC-CHAT-02 no replay
    for p in out_dir.glob(f"{src.id}_chat*"):
        times = parse_youtube_live_chat(p) if lang == "live_chat" else parse_twitch_rechat(p)
        if times:
            src.chat_times = times
            return times
    return []


# ------------------------------------------------------------------ transcript
def parse_json3(path: Path) -> list[Word]:
    """YouTube auto-captions (json3) give word-level offsets for free."""
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    words = []
    for ev in d.get("events", []):
        t0 = ev.get("tStartMs", 0) / 1000
        segs = [s for s in ev.get("segs", []) if s.get("utf8", "").strip()]
        for i, s in enumerate(segs):
            st = t0 + s.get("tOffsetMs", 0) / 1000
            nxt = t0 + segs[i + 1].get("tOffsetMs", 0) / 1000 if i + 1 < len(segs) else \
                t0 + ev.get("dDurationMs", 1000) / 1000
            words.append(Word(round(st, 3), round(max(st + 0.05, nxt), 3), s["utf8"].strip()))
    return words


def transcribe(path: Path, model: str = "large-v3-turbo", language: str | None = None) -> list[Word]:
    """Local faster-whisper with word timestamps (optional dependency)."""
    from faster_whisper import WhisperModel
    m = WhisperModel(model, compute_type="auto")
    segs, _ = m.transcribe(str(path), word_timestamps=True, vad_filter=True, language=language)
    return [Word(round(w.start, 3), round(w.end, 3), w.word.strip()) for s in segs for w in (s.words or [])]


# ------------------------------------------------------------------ live
class LiveRecorder:
    """Rolling capture of a live stream into N-second segments (yt-dlp -> ffmpeg segmenter)."""

    def __init__(self, url: str, out_dir: Path, segment_s: int = 30):
        self.url, self.out_dir, self.segment_s = url, Path(out_dir), segment_s
        self.proc: subprocess.Popen | None = None

    def start(self) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        ytdlp = subprocess.Popen(["yt-dlp", "-q", "-f", "b[height<=720]/b", "-o", "-", self.url],
                                 stdout=subprocess.PIPE)
        self.proc = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-i", "pipe:0", "-c", "copy", "-f", "segment",
             "-segment_time", str(self.segment_s), "-reset_timestamps", "1", "-strftime", "1",
             str(self.out_dir / "seg_%Y%m%d_%H%M%S.ts")], stdin=ytdlp.stdout)

    def segments(self) -> list[Path]:
        segs = sorted(self.out_dir.glob("seg_*.ts"))
        return segs[:-1]          # last one is still being written (EC-LIVE-01)

    def stop(self) -> None:
        if self.proc:
            self.proc.terminate()
