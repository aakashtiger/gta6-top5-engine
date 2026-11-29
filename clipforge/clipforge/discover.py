"""Research: find source videos for a recipe across platforms.

Adapters return lightweight leads; ingest.fetch_info verifies each one.
Ranking uses *outlier* reach (views vs the creator's typical views, per hour of
age), the idea measured in gta6-top5-engine app/editorial/outliers.py: a 50k
view clip on a 2k-subscriber channel beats a 500k view clip on a 10M channel.

Platform reality (2026), to be re-checked before launch:
  YouTube  : Data API search (key) or yt-dlp ytsearch (no key, slower)
  Twitch   : Helix "Get Clips" by game/broadcaster + period — human-curated clips, gold
  Reddit   : public JSON listing per subreddit (rate limited; OAuth for volume)
  X        : paid API tier needed for search
  Instagram/Facebook : no public search; only URLs the user supplies, or Graph API
                       hashtag search on a connected business account
"""
from __future__ import annotations

import json
import math
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field


@dataclass
class Lead:
    url: str
    platform: str
    title: str = ""
    creator: str = ""
    views: int = 0
    age_hours: float | None = None
    creator_median_views: int | None = None
    extra: dict = field(default_factory=dict)

    @property
    def outlier(self) -> float:
        base = max(self.creator_median_views or 1000, 100)
        age = max(self.age_hours or 24, 1)
        return math.log10(1 + self.views / base) / math.log10(2 + age / 24)


def expand_queries(recipe: dict, params: dict) -> list[str]:
    qs = recipe.get("research", {}).get("queries", []) or ["{topic}"]
    out = []
    for q in qs:
        try:
            out.append(q.format(**{"game": "", "topic": "", **params}).strip())
        except KeyError:
            continue                                                  # EC-RES-01 template param missing
    return [q for q in dict.fromkeys(out) if q]


def youtube_search(query: str, n: int = 20) -> list[Lead]:
    import yt_dlp
    with yt_dlp.YoutubeDL({"quiet": True, "extract_flat": True, "skip_download": True}) as y:
        res = y.extract_info(f"ytsearch{n}:{query}", download=False)
    now = time.time()
    out = []
    for e in res.get("entries") or []:
        ts = e.get("timestamp")
        out.append(Lead(e.get("url") or f"https://www.youtube.com/watch?v={e['id']}", "youtube",
                        e.get("title", ""), e.get("channel") or e.get("uploader") or "",
                        int(e.get("view_count") or 0), (now - ts) / 3600 if ts else None))
    return out


def reddit_search(subreddit: str, query: str, n: int = 25, t: str = "day") -> list[Lead]:
    url = (f"https://www.reddit.com/r/{subreddit}/search.json?"
           + urllib.parse.urlencode({"q": query, "restrict_sr": 1, "sort": "top", "t": t, "limit": n}))
    req = urllib.request.Request(url, headers={"User-Agent": "clipforge/0.1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read())
    now = time.time()
    out = []
    for c in data.get("data", {}).get("children", []):
        d = c["data"]
        if not d.get("is_video") and "v.redd.it" not in d.get("url", "") and "youtu" not in d.get("url", ""):
            continue                                                  # EC-RES-02 non-video post
        out.append(Lead("https://www.reddit.com" + d["permalink"], "reddit", d.get("title", ""),
                        d.get("author", ""), int(d.get("score", 0)) * 50,   # upvotes -> rough view proxy
                        (now - d["created_utc"]) / 3600))
    return out


def twitch_top_clips(client_id: str, token: str, game_id: str | None = None,
                     broadcaster_id: str | None = None, hours: int = 24, n: int = 50) -> list[Lead]:
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - hours * 3600))
    q = {"first": n, "started_at": started}
    if game_id:
        q["game_id"] = game_id
    if broadcaster_id:
        q["broadcaster_id"] = broadcaster_id
    req = urllib.request.Request("https://api.twitch.tv/helix/clips?" + urllib.parse.urlencode(q),
                                 headers={"Client-Id": client_id, "Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read())
    return [Lead(c["url"], "twitch", c["title"], c["broadcaster_name"], c["view_count"], None,
                 extra={"vod_id": c.get("video_id"), "vod_offset": c.get("vod_offset")})
            for c in data.get("data", [])]


def dedupe_and_rank(leads: list[Lead], reject_words=("compilation", "best of", "top 10", "reupload")) -> list[Lead]:
    seen, out = set(), []
    for lead in sorted(leads, key=lambda x: x.outlier, reverse=True):
        key = lead.url.split("?")[0].rstrip("/").lower()
        if key in seen:
            continue                                                  # EC-RES-03 same video twice
        if any(w in lead.title.lower() for w in reject_words):
            continue                                                  # EC-RES-04 third-party compilations
        seen.add(key)
        out.append(lead)
    return out
