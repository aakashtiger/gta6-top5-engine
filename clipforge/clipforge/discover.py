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
    duration: float | None = None
    kind: str = ""                 # vod | short | live | clip, when the listing says
    extra: dict = field(default_factory=dict)

    @property
    def outlier(self) -> float:
        base = max(self.creator_median_views or 1000, 100)
        age = max(self.age_hours or 24, 1)
        return math.log10(1 + self.views / base) / math.log10(2 + age / 24)


def expand_queries(recipe: dict, params: dict) -> list[str]:
    """Search phrases for this format. Format defaults (e.g. the game) fill in what the user left out.
    A format that needs a topic and has none yields no queries rather than a meaningless search."""
    import re as _re
    research = recipe.get("research", {})
    qs = research.get("queries", []) or ["{topic}"]
    vals = {"game": "", "topic": "", "sport": "", **recipe.get("params", {}), **{k: v for k, v in params.items() if v}}
    if research.get("needs_topic") and not str(vals.get("topic", "")).strip():
        return []                                                     # EC-RES-09
    out = []
    for q in qs:
        try:
            out.append(_re.sub(r"\s+", " ", q.format(**vals)).strip())
        except KeyError:
            continue                                                  # EC-RES-01 template param missing
    return [q for q in dict.fromkeys(out) if len(q.split()) >= 2 or (q and not research.get("needs_topic"))]


def youtube_search(query: str, n: int = 20) -> list[Lead]:
    import yt_dlp
    with yt_dlp.YoutubeDL({"quiet": True, "extract_flat": True, "skip_download": True}) as y:
        res = y.extract_info(f"ytsearch{n}:{query}", download=False)
    now = time.time()
    out = []
    for e in res.get("entries") or []:
        ts = e.get("timestamp")
        url = e.get("url") or f"https://www.youtube.com/watch?v={e['id']}"
        dur = e.get("duration")
        kind = "live" if e.get("live_status") == "is_live" else "short" if "/shorts/" in url or (dur and dur <= 180) else "vod"
        out.append(Lead(url, "youtube", e.get("title", ""), e.get("channel") or e.get("uploader") or "",
                        int(e.get("view_count") or 0), (now - ts) / 3600 if ts is not None else None,
                        duration=float(dur) if dur else None, kind=kind))
    return out


def expand_channel(url: str, n: int = 15) -> list[Lead]:
    """A channel, playlist or profile link -> its latest videos (yt-dlp flat listing).

    Works for YouTube channels and their /shorts and /streams tabs, Twitch channel
    video lists, and other playlist-like pages yt-dlp supports (EC-SRC-05).
    """
    import yt_dlp
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "extract_flat": "in_playlist",
                           "skip_download": True, "playlistend": n}) as y:
        res = y.extract_info(url, download=False)
    entries = res.get("entries") or []
    flat = []
    for e in entries:                                  # channel pages nest tabs one level down
        flat += (e.get("entries") or []) if e.get("_type") == "playlist" else [e]
    now = time.time()
    plat = (res.get("extractor_key") or "").lower().split(":")[0].replace("tab", "") or "unknown"
    out = []
    for e in flat[:n]:
        u = e.get("url") or e.get("webpage_url")
        if not u:
            continue
        ts, dur = e.get("timestamp"), e.get("duration")
        out.append(Lead(u, plat, e.get("title", ""), res.get("channel") or res.get("uploader") or res.get("title") or "",
                        int(e.get("view_count") or 0), (now - ts) / 3600 if ts is not None else None,
                        duration=float(dur) if dur else None,
                        kind="live" if e.get("live_status") == "is_live" else "short" if dur and dur <= 180 else "vod"))
    return out


def screen(lead: Lead, recipe: dict) -> str | None:
    """Stage 0 (SOP 4.1): the only pass that rejects on metadata. Returns a reason or None.

    Nothing later is decided from a title; this only removes what cannot work:
    too old for the format, wrong kind, shorter than one clip, or a compilation.
    """
    src = recipe.get("sources", {})
    max_age = src.get("max_age_hours")
    if max_age and lead.age_hours is not None and lead.age_hours > max_age:
        return f"too_old ({lead.age_hours:.0f} h, format wants under {max_age} h)"       # EC-RES-06
    kinds = src.get("kinds")
    if kinds and lead.kind and lead.kind not in kinds:
        return f"wrong_kind ({lead.kind})"
    if lead.duration is not None and lead.kind != "live":
        if lead.duration < recipe["clip_seconds"]["min"] * 0.5:
            return f"too_short ({lead.duration:.0f} s)"                                 # EC-RES-07
        max_min = src.get("max_source_minutes")
        if max_min and lead.duration > max_min * 60:
            return f"too_long ({lead.duration / 60:.0f} min)"
    if src.get("reject_compilations", True):
        t = lead.title.lower()
        if any(w in t for w in ("compilation", "best of", "top 10", "top 20", "reupload", "moments #", "funny moments")):
            return "compilation"                                                        # EC-RES-04
    return None


def run(recipe: dict, params: dict, creds: dict | None = None, max_leads: int = 20,
        searchers: dict | None = None) -> dict:
    """Run every ready discovery method for this format and say what each one did.

    Coverage is recorded, not asserted (SOP 3.3.1): a method that found nothing still
    reports what it looked at, and a method that could not run says why, so a broken
    adapter or missing login is never reported as "no footage out there" (EC-RES-08).
    """
    from . import platforms
    creds = creds or {}
    plan = platforms.research_plan(recipe, {k for k, v in creds.items() if v})
    queries = expand_queries(recipe, params)
    no_topic = not queries and recipe.get("research", {}).get("needs_topic")
    S = {"youtube.search": lambda q: youtube_search(q, n=max_leads),
         "reddit.subreddit_top": None, "twitch.top_clips": None, **(searchers or {})}
    leads: list[Lead] = []
    coverage = []
    for row in plan:
        key = f"{row['platform']}.{row['method']}"
        if row["status"] != "ready":
            coverage.append({**row, "found": 0})
            continue
        found, looked, err = [], [], None
        try:
            if no_topic and key != "twitch.top_clips":
                err = "this format needs a topic to search for (for example a show, a product type or a car)"
            elif key == "youtube.search":
                for q in queries:
                    looked.append(q)
                    found += S[key](q)
            elif key == "reddit.subreddit_top":
                subs = recipe.get("sources", {}).get("subreddits", [])
                t = "day" if (recipe.get("sources", {}).get("max_age_hours") or 9999) <= 48 else "week"
                fn = S.get(key) or (lambda sub, q: reddit_search(sub, q, n=max_leads, t=t))
                for sub in subs:
                    for q in queries[:2] or [""]:
                        looked.append(f"r/{sub}: {q}")
                        found += fn(sub, q)
                if not subs:
                    err = "this format lists no subreddits"
            elif key == "twitch.top_clips":
                c = creds.get("twitch") or {}
                gid = recipe.get("sources", {}).get("twitch_game_id") or params.get("twitch_game_id")
                hours = int(recipe.get("sources", {}).get("max_age_hours") or 168)
                fn = S.get(key) or (lambda: twitch_top_clips(c.get("client_id", ""), c.get("access_token", ""),
                                                             game_id=gid, hours=hours, n=max_leads))
                looked.append(f"game {gid}, last {hours} h")
                if not gid:
                    err = "no Twitch game id for this format"
                else:
                    found += fn()
            elif key.endswith(".channel"):
                looked.append("channels are added from links you paste")
            else:
                err = "no adapter yet"
        except Exception as e:                                        # EC-RES-05 adapter down
            err = str(e)[:200]
        coverage.append({**row, "status": "blocked" if err else "checked", "looked_at": looked,
                         "found": len(found), **({"error": err} if err else {})})
        leads += found
    screened, rejected = [], []
    for lead in leads:
        why = screen(lead, recipe)
        (rejected if why else screened).append((lead, why))
    ranked = dedupe_and_rank([l for l, _ in screened], reject_words=())[:max_leads]
    return {"leads": ranked, "coverage": coverage,
            "screened_out": [{"url": l.url, "title": l.title, "why": w} for l, w in rejected][:50]}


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
