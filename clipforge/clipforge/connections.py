"""Accounts and keys: what each platform needs for each job, and how to set it up.

Three jobs need access, and they differ per platform:
    research   finding videos to clip
    publish    uploading or scheduling finished videos
    analytics  reading how published videos performed

For every (platform, job) this module says whether access is needed at all, which
fields the user must provide, the steps to get them, what it costs, and the limits
that surprise people. Credentials live in one local file with owner-only
permissions; values are never returned, logged or sent anywhere but the platform.

Rows were checked on the date in CHECKED. Platform rules change often: every guide
links to the platform's own page, and `stale()` flags rows older than 90 days.
"""
from __future__ import annotations

import json
import os
import time
from datetime import date
from pathlib import Path

CHECKED = "2026-11-29"

# status meanings: "none" no access needed · "key" fields required · "manual" no API route we support,
# the app prepares an upload kit · "unsupported" not possible
GUIDE: dict[str, dict] = {
    "youtube": {
        "label": "YouTube",
        "fields": ["client_id", "client_secret", "refresh_token"],
        "research": {"mode": "none", "note": "Search and downloads need no account."},
        "publish": {
            "mode": "key", "cost": "Free. Default quota allows about 6 uploads a day.",
            "steps": [
                "Open console.cloud.google.com, create a project, and enable 'YouTube Data API v3' and 'YouTube Analytics API'.",
                "Under 'OAuth consent screen' choose External, add your Google account as a test user, then press 'Publish app' so the sign-in does not expire every 7 days.",
                "Under 'Credentials' create an 'OAuth client ID' of type 'Desktop app'. Copy the client ID and client secret here.",
                "Press 'Connect YouTube' in this app. A browser opens; sign in with the channel's account and allow access. The refresh token is saved for you.",
            ],
            "warnings": [
                "Until Google audits your API project, videos uploaded through the API can be locked to private. Upload as unlisted or scheduled-private until the audit passes; the app reads the privacy back after each upload and tells you if this happened.",
                "A scheduled upload starts private and YouTube makes it public at the time you set.",
            ],
            "docs": "https://developers.google.com/youtube/v3/guides/uploading_a_video",
        },
        "analytics": {"mode": "key", "note": "Same connection. Retention curves need the YouTube Analytics API enabled (step 1).",
                      "docs": "https://developers.google.com/youtube/analytics"},
    },
    "instagram": {
        "label": "Instagram",
        "fields": ["access_token", "ig_user_id"],
        "research": {"mode": "none", "note": "No search exists. Paste Reel links. Private or login-walled Reels need a browser cookies file."},
        "publish": {
            "mode": "key", "cost": "Free.",
            "steps": [
                "Switch the Instagram account to a Professional account (Creator or Business) in the Instagram app settings.",
                "Link it to a Facebook Page you manage.",
                "At developers.facebook.com create an app, add the Instagram product, and generate a long-lived access token with the content publishing and insights permissions.",
                "Paste the token and the Instagram user ID here. The app refreshes the token before it expires (about every 60 days).",
            ],
            "warnings": ["Reels must be 9:16. Long 1080p masters can fail Meta's ingest; the app sends a 720p delivery copy of the same edit when needed."],
            "docs": "https://developers.facebook.com/docs/instagram-platform/content-publishing",
        },
        "analytics": {"mode": "key", "note": "Same connection (insights permission). Views, reach, likes, comments, shares, saves.",
                      "docs": "https://developers.facebook.com/docs/instagram-platform/insights"},
    },
    "facebook": {
        "label": "Facebook",
        "fields": ["page_id", "page_access_token"],
        "research": {"mode": "none", "note": "No search exists. Paste video or Reel links."},
        "publish": {"mode": "manual", "note": "The app prepares an upload kit (video, caption, hashtags). A Page uploader is planned; it uses the same Meta app as Instagram.",
                    "docs": "https://developers.facebook.com/docs/video-api/guides/reels-publishing"},
        "analytics": {"mode": "manual", "note": "Enter results by hand or connect later."},
    },
    "x": {
        "label": "X",
        "fields": ["client_id", "client_secret", "refresh_token"],
        "research": {"mode": "key", "cost": "Pay per use: you buy credits and each post returned by a search is charged. No free tier for search.",
                     "note": "Optional. Pasted post links work without an account.",
                     "docs": "https://docs.x.com/x-api/getting-started/pricing"},
        "publish": {"mode": "manual", "cost": "Posting through the API is charged per post, with video upload on OAuth 2.0.",
                    "note": "The app prepares an upload kit. An API uploader is planned.",
                    "docs": "https://docs.x.com/x-api/getting-started/pricing"},
        "analytics": {"mode": "manual", "note": "Reading your own posts' metrics through the API is charged per read."},
    },
    "reddit": {
        "label": "Reddit",
        "fields": ["client_id", "client_secret", "username", "password"],
        "research": {"mode": "none", "note": "Public subreddit feeds work without an account but are rate limited. Add a 'script' app at reddit.com/prefs/apps for higher limits.",
                     "docs": "https://www.reddit.com/prefs/apps"},
        "publish": {"mode": "manual", "note": "The app prepares an upload kit with a title under 300 characters. Each subreddit has its own rules on self-promotion and reposts; check before posting."},
        "analytics": {"mode": "manual", "note": "Upvotes and comments are public; enter them or connect later."},
    },
    "twitch": {
        "label": "Twitch",
        "fields": ["client_id", "access_token"],
        "research": {"mode": "key", "cost": "Free.",
                     "steps": ["At dev.twitch.tv/console register an application (any name, redirect http://localhost).",
                               "Copy the Client ID. Generate an app access token (client credentials) and paste both here."],
                     "note": "Needed only for 'top clips by game'. Channel and VOD links work without it.",
                     "docs": "https://dev.twitch.tv/docs/api/clips"},
        "publish": {"mode": "unsupported", "note": "Twitch is a source here, not a destination."},
        "analytics": {"mode": "unsupported"},
    },
    "kick": {
        "label": "Kick", "fields": [],
        "research": {"mode": "none", "note": "Paste channel, VOD or clip links."},
        "publish": {"mode": "unsupported"}, "analytics": {"mode": "unsupported"},
    },
    "tiktok": {
        "label": "TikTok", "fields": [],
        "research": {"mode": "none", "note": "No search exists. Paste video links."},
        "publish": {"mode": "manual",
                    "note": "The app prepares an upload kit. TikTok's posting API keeps unaudited apps private-only, and its guidelines reject apps that copy content from other platforms, so posting is done by you in the TikTok app.",
                    "docs": "https://developers.tiktok.com/doc/content-sharing-guidelines"},
        "analytics": {"mode": "manual"},
    },
}

AI_GUIDE = {
    "assistant": {"label": "Your AI assistant (Claude Desktop, Codex, Gemini CLI)", "fields": [],
                  "note": "Interactive work runs through your assistant's own subscription over MCP. Nothing to enter here."},
    "anthropic": {"label": "Anthropic API key", "fields": ["api_key"], "note": "For unattended runs (auto-publish, live clipping)."},
    "openai": {"label": "OpenAI API key", "fields": ["api_key"], "note": "For unattended runs, or OpenAI voices."},
    "deepseek": {"label": "DeepSeek API key", "fields": ["api_key"],
                 "note": "Cheap for scripts and titles. Check that the model you pick accepts images before using it to watch or judge footage."},
    "openrouter": {"label": "OpenRouter API key", "fields": ["api_key"], "note": "One key for many models."},
    "elevenlabs": {"label": "ElevenLabs API key", "fields": ["api_key"], "note": "Optional premium narration voices."},
}
JOBS = ("research", "publish", "analytics")


class ConnectionError_(ValueError):
    pass


class Store:
    """Local credential file. Owner-only permissions; values never leave through status()."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def _load(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text())
        except json.JSONDecodeError:
            raise ConnectionError_("credentials file is not valid JSON; fix or delete it") from None   # EC-CONN-01

    def get(self, name: str) -> dict:
        return dict(self._load().get(name) or {})

    def all(self) -> dict:
        return self._load()

    def set(self, name: str, fields: dict) -> dict:
        allowed = set((GUIDE.get(name) or AI_GUIDE.get(name) or {}).get("fields", []))
        if name not in GUIDE and name not in AI_GUIDE:
            raise ConnectionError_(f"unknown connection {name!r}")
        extra = set(fields) - allowed - {"graph_version", "channel_id"}
        if extra:
            raise ConnectionError_(f"{name} does not use: {', '.join(sorted(extra))}")              # EC-CONN-02
        data = self._load()
        cur = dict(data.get(name) or {})
        for k, v in fields.items():
            if v in (None, ""):
                cur.pop(k, None)
            else:
                cur[k] = str(v).strip()
        data[name] = cur
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1))
        os.chmod(tmp, 0o600)                                                                    # EC-CONN-03
        tmp.replace(self.path)
        return self.status_of(name)

    def disconnect(self, name: str) -> None:
        data = self._load()
        data.pop(name, None)
        self.path.write_text(json.dumps(data, indent=1))
        os.chmod(self.path, 0o600)

    def missing(self, name: str) -> list[str]:
        have = self.get(name)
        return [f for f in (GUIDE.get(name) or AI_GUIDE.get(name) or {}).get("fields", []) if not have.get(f)]

    def ready(self, name: str) -> bool:
        g = GUIDE.get(name) or AI_GUIDE.get(name)
        return bool(g) and bool(g.get("fields")) and not self.missing(name)

    def status_of(self, name: str) -> dict:
        g = GUIDE[name] if name in GUIDE else AI_GUIDE[name]
        out = {"name": name, "label": g["label"], "connected": self.ready(name), "missing": self.missing(name),
               "saved_fields": sorted(self.get(name))}                      # names only, never values
        if name in GUIDE:
            for job in JOBS:
                j = g.get(job, {"mode": "unsupported"})
                mode = j["mode"]
                state = {"none": "works without an account", "unsupported": "not available",
                         "manual": "manual: the app prepares an upload kit" if job == "publish" else "manual entry",
                         "key": "connected" if self.ready(name) else "needs setup"}[mode]
                out[job] = {"mode": mode, "state": state, "ready": mode == "none" or (mode == "key" and self.ready(name)),
                            **{k: j[k] for k in ("note", "cost", "steps", "warnings", "docs") if k in j}}
        else:
            out["note"] = g.get("note", "")
        return out

    def status(self) -> dict:
        return {"platforms": [self.status_of(n) for n in GUIDE], "ai": [self.status_of(n) for n in AI_GUIDE],
                "checked": CHECKED, "stale": stale()}

    def connected_names(self) -> set[str]:
        return {n for n in list(GUIDE) + list(AI_GUIDE) if self.ready(n)}


def stale(today: date | None = None, days: int = 90) -> bool:
    """Guides older than `days` should be re-verified before trusting costs and limits (EC-CONN-04)."""
    y, m, d = map(int, CHECKED.split("-"))
    return ((today or date.today()) - date(y, m, d)).days > days


def publish_route(store: Store, platform: str) -> str:
    """'api' when we can upload for the user, 'manual' when we prepare a kit, 'setup' when keys are missing."""
    g = GUIDE.get(platform)
    if not g:
        raise ConnectionError_(f"unknown platform {platform!r}")
    mode = g["publish"]["mode"]
    if mode == "unsupported":
        raise ConnectionError_(f"{g['label']} is not a publishing destination")
    if mode == "manual":
        return "manual"
    return "api" if store.ready(platform) else "setup"


