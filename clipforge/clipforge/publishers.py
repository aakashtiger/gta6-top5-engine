"""Real publishing and metrics, on top of the vendored platform clients.

    YouTubePublisher    resumable upload, native scheduling (publishAt), privacy read-back
    InstagramPublisher  resumable Reel upload, lighter delivery copy when the master is heavy
    ManualKit           platforms without a supported API route: a folder with the video,
                        caption and steps, so the user posts it themselves
    Queue               platforms with no native scheduling are published by the app when due

Every publisher returns a receipt; nothing claims "published" that was not observed.
"""
from __future__ import annotations

import json
import secrets
import shutil
import subprocess
import time
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import HTTPServer
from pathlib import Path

from . import connections
from .media import probe
from .publish import LIMITS, PostSpec, PublishError
from .social import api, google_auth
from .social.instagram import Instagram
from .social.youtube import YouTube

YT_CATEGORY = {"gaming": "20", "sports": "17", "auto": "2", "lifestyle": "26", "podcast": "22", "irl": "24"}


def _limits(platform: str, spec: PostSpec) -> list[str]:
    lim, out = LIMITS.get(platform, {}), []
    if lim.get("title") and len(spec.title) > lim["title"]:
        out.append(f"title over {lim['title']} characters")
    if lim.get("desc") and len(spec.description) > lim["desc"]:
        out.append(f"description over {lim['desc']} characters")
    return out


class YouTubePublisher:
    platform = "youtube"

    def __init__(self, creds: dict, category: str = "gaming"):
        self.yt, self.category = YouTube(creds), category

    def validate(self, spec: PostSpec) -> list[str]:
        out = _limits("youtube", spec)
        if not spec.title.strip():
            out.append("YouTube needs a title")
        return out

    def upload(self, spec: PostSpec) -> dict:
        probs = self.validate(spec)
        if probs:
            raise PublishError("; ".join(probs))
        info = probe(spec.path)
        short = spec.aspect == "9:16" and info["duration"] <= LIMITS["youtube"]["short_max_s"]
        scheduled = bool(spec.publish_at)
        res = self.yt.upload(spec.path, spec.title, spec.description, spec.tags, when=spec.publish_at,
                             privacy="private" if scheduled else spec.privacy,
                             category_id=YT_CATEGORY.get(self.category, "22"), short=short)
        receipt = {"platform": "youtube", "id": res["id"], "url": res["url"], "scheduled": res.get("scheduled_for"),
                   "requested_privacy": "public at schedule" if scheduled else spec.privacy}
        try:                                                # EC-PUB-04 read back what YouTube actually stored
            actual = (self.yt.video(res["id"]).get("status") or {}).get("privacyStatus")
            receipt["privacy"] = actual
            if not scheduled and spec.privacy == "public" and actual != "public":
                receipt["warning"] = ("YouTube stored this as " + str(actual) + ". Uploads from an API project that "
                                      "has not passed Google's audit are locked to private; see Connections.")
        except api.HttpError as e:
            receipt["warning"] = "uploaded, but the privacy could not be read back: " + str(e)[:120]
        return receipt

    def metrics(self, ident: str, published: datetime | None = None) -> dict:
        out = dict(self.yt.statistics(ident))
        end = datetime.now(timezone.utc)
        start = (published or end - timedelta(days=28))
        try:
            a = self.yt.analytics(ident, start, end)
            out.update({"avg_view_seconds": a.get("averageViewDuration"), "avg_view_pct": a.get("averageViewPercentage"),
                        "shares": a.get("shares"), "watch_minutes": a.get("estimatedMinutesWatched")})
            out["retention"] = self.yt.retention(ident, start, end)
        except api.HttpError as e:                          # EC-PERF-01 analytics scope or delay
            out["analytics_gap"] = str(e)[:160]
        return {k: v for k, v in out.items() if v is not None}


def delivery_copy(path: str, max_seconds: float = 45.0) -> str:
    """Instagram's ingest fails on long 1080p masters; send a 720x1280 copy of the same edit
    (gta6-top5-engine delivery.py). A transport decision, never a content edit."""
    info = probe(path)
    if info["height"] <= 1280 or info["duration"] <= max_seconds:
        return path
    out = str(Path(path).with_name(Path(path).stem + "_ig720.mp4"))
    if not Path(out).exists():
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", path, "-vf", "scale=720:1280", "-c:v", "libx264",
                            "-b:v", "1800k", "-maxrate", "2200k", "-bufsize", "3600k", "-c:a", "aac", "-b:a", "96k",
                            "-movflags", "+faststart", out], capture_output=True)
        if r.returncode != 0:
            raise PublishError("could not build the Instagram delivery copy")
    return out


class InstagramPublisher:
    platform = "instagram"
    native_scheduling = False

    def __init__(self, creds: dict):
        self.ig = Instagram(creds)

    def validate(self, spec: PostSpec) -> list[str]:
        out = _limits("instagram", spec)
        if spec.aspect != "9:16":
            out.append("Instagram Reels must be 9:16")                             # EC-PUB-02
        return out

    def caption(self, spec: PostSpec) -> str:
        tags = " ".join("#" + t.lstrip("#") for t in spec.tags[:5])
        body = spec.description or spec.title
        return (body + ("\n\n" + tags if tags else ""))[:2200]

    def upload(self, spec: PostSpec) -> dict:
        probs = self.validate(spec)
        if probs:
            raise PublishError("; ".join(probs))
        container = self.ig.create_reel_upload(self.caption(spec))
        self.ig.upload_video(container, delivery_copy(spec.path))
        self.ig.wait(container)
        media = self.ig.publish(container)
        link = self.ig.permalink(media)
        return {"platform": "instagram", "id": media, "url": link.get("permalink"), "scheduled": None}

    def metrics(self, ident: str, published: datetime | None = None) -> dict:
        return dict(self.ig.insights(ident))


KIT_STEPS = {
    "facebook": ["Open your Page, choose Reel (or Video), and upload video.mp4.", "Paste caption.txt as the description.", "Post or schedule."],
    "x": ["Start a new post and attach video.mp4.", "Paste the first line of caption.txt (X allows 280 characters without Premium).", "Post."],
    "reddit": ["Pick a subreddit whose rules allow your post.", "Create a video post, upload video.mp4, and use title.txt as the title.", "Post."],
    "tiktok": ["Open TikTok, tap +, and upload video.mp4.", "Paste caption.txt as the caption.", "Post."],
}


class ManualKit:
    """Everything needed to post by hand, in one folder."""

    def __init__(self, platform: str, root: Path):
        self.platform, self.root = platform, Path(root)

    def validate(self, spec: PostSpec) -> list[str]:
        return []

    def upload(self, spec: PostSpec) -> dict:
        d = self.root / self.platform / Path(spec.path).stem
        d.mkdir(parents=True, exist_ok=True)
        shutil.copy2(spec.path, d / "video.mp4")
        lim = LIMITS.get(self.platform, {})
        tags = " ".join("#" + t.lstrip("#") for t in spec.tags)
        caption = (spec.description or spec.title) + ("\n\n" + tags if tags else "")
        if lim.get("desc"):
            caption = caption[: lim["desc"]]
        (d / "caption.txt").write_text(caption, encoding="utf-8")
        (d / "title.txt").write_text(spec.title[: lim.get("title") or 300], encoding="utf-8")
        steps = KIT_STEPS.get(self.platform, ["Upload video.mp4 and paste caption.txt."])
        (d / "HOW_TO_POST.txt").write_text("\n".join(f"{i + 1}. {s}" for i, s in enumerate(steps))
                                           + (f"\n\nSuggested time: {spec.publish_at}" if spec.publish_at else ""), encoding="utf-8")
        return {"platform": self.platform, "id": None, "manual": True, "kit": str(d), "steps": steps,
                "scheduled": spec.publish_at}


class Queue:
    """Posts waiting for their time, for platforms without native scheduling (EC-PUB-09)."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def rows(self) -> list[dict]:
        return json.loads(self.path.read_text()) if self.path.exists() else []

    def _save(self, rows: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(rows, indent=1))

    def add(self, platform: str, spec: PostSpec, project_id: str, video: int) -> dict:
        row = {"key": f"{project_id}:{video}:{platform}", "platform": platform, "project_id": project_id,
               "video": video, "due": spec.publish_at, "spec": spec.__dict__, "state": "queued", "attempts": 0}
        rows = [r for r in self.rows() if r["key"] != row["key"]]      # EC-PUB-07 one entry per video+platform
        self._save(rows + [row])
        return row

    def due(self, now: datetime | None = None) -> list[dict]:
        now = now or datetime.now(timezone.utc)
        return [r for r in self.rows() if r["state"] == "queued"
                and (not r["due"] or datetime.fromisoformat(r["due"]) <= now)]

    def mark(self, key: str, state: str, **extra) -> None:
        rows = self.rows()
        for r in rows:
            if r["key"] == key:
                r.update({"state": state, "attempts": r["attempts"] + 1, **extra})
        self._save(rows)


def make(platform: str, store: connections.Store, kits_root: Path, category: str = "gaming"):
    """The right publisher for a platform given what the user has connected."""
    route = connections.publish_route(store, platform)
    if route == "setup":
        raise PublishError(f"{connections.GUIDE[platform]['label']} is not connected yet. Open Connections to set it up.")
    if route == "manual":
        return ManualKit(platform, kits_root)
    if platform == "youtube":
        return YouTubePublisher(store.get("youtube"), category)
    if platform == "instagram":
        return InstagramPublisher(store.get("instagram"))
    return ManualKit(platform, kits_root)


def connect_youtube(store: connections.Store, timeout: int = 300, open_browser=webbrowser.open) -> dict:
    """Browser sign-in for YouTube (PKCE, loopback). Needs client_id and client_secret saved first."""
    app = store.get("youtube")
    if not app.get("client_id") or not app.get("client_secret"):
        raise connections.ConnectionError_("save the client ID and client secret first (Connections, YouTube, step 3)")
    verifier, challenge = google_auth.pkce()
    state = secrets.token_urlsafe(24)
    server = HTTPServer(("127.0.0.1", 0), google_auth._Catcher)
    redirect = f"http://127.0.0.1:{server.server_port}/"
    try:
        open_browser(google_auth.auth_url(app, redirect, state, challenge))
        query = google_auth.wait_for_code(server, timeout)
    finally:
        server.server_close()
    if query.get("error"):
        raise connections.ConnectionError_("Google returned: " + query["error"][0])
    if (query.get("state") or [""])[0] != state:
        raise connections.ConnectionError_("sign-in state mismatch; try again")
    tokens = google_auth.exchange(app, query["code"][0], verifier, redirect)
    store.set("youtube", {"refresh_token": tokens["refresh_token"]})
    channel = YouTube(store.get("youtube")).channel()
    store.set("youtube", {"channel_id": channel.get("id")})
    return {"channel": channel.get("title"), "handle": channel.get("handle")}


def test_connection(platform: str, store: connections.Store) -> dict:
    """One cheap authenticated call to prove the saved credentials work."""
    try:
        if platform == "youtube":
            c = YouTube(store.get("youtube")).channel()
            return {"ok": True, "account": c.get("title")}
        if platform == "instagram":
            a = Instagram(store.get("instagram")).account()
            return {"ok": True, "account": a.get("username") or a.get("id")}
    except (api.HttpError, ValueError) as e:
        return {"ok": False, "error": api.redact(str(e))[:240]}
    return {"ok": None, "note": "no live check for this platform yet"}


