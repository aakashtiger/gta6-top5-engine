"""What each platform can give us, what it needs, and which categories it suits.

One table answers three questions the rest of the system kept guessing at:
  * which KINDS of source a platform has (live, long uploads, shorts, clips)
  * how we can DISCOVER there, and whether that needs the user's credentials
  * which side evidence it carries (chat replay, most-replayed, comments, captions)

Fit is advice, not a wall: Twitch is mostly gaming and IRL, but a user may paste
any link from any platform into any format. Fit only decides where RESEARCH looks
by default. Facts here change; `checked` records when each row was last verified.
"""
from __future__ import annotations

PLATFORMS: dict[str, dict] = {
    "youtube": {
        "label": "YouTube",
        "kinds": ["vod", "short", "live"],
        "discover": [
            {"method": "search", "needs": None, "what": "keyword search, long-form and Shorts"},
            {"method": "channel", "needs": None, "what": "a channel's latest videos, Shorts or streams"},
        ],
        "evidence": ["captions", "chapters", "most_replayed", "comments", "live_chat"],
        "links": True,
        "fit": {"gaming": 3, "podcast": 3, "sports": 3, "irl": 2, "lifestyle": 3, "auto": 3},
        "notes": "Richest evidence of any platform. Most-replayed only exists on videos with enough views.",
    },
    "twitch": {
        "label": "Twitch",
        "kinds": ["live", "vod", "clip"],
        "discover": [
            {"method": "top_clips", "needs": "twitch", "what": "top viewer-made clips by game or channel in a time window"},
            {"method": "channel", "needs": None, "what": "a channel's recent VODs"},
        ],
        "evidence": ["chat_replay"],
        "links": True,
        "fit": {"gaming": 3, "irl": 3, "sports": 1, "podcast": 1, "lifestyle": 0, "auto": 0},
        "notes": "VODs expire (often within 7-60 days) and may have muted audio. Clips are already human-picked.",
    },
    "kick": {
        "label": "Kick",
        "kinds": ["live", "vod", "clip"],
        "discover": [],
        "evidence": [],
        "links": True,
        "fit": {"gaming": 2, "irl": 3, "sports": 0, "podcast": 0, "lifestyle": 0, "auto": 0},
        "notes": "No stable public search. Paste channel, VOD or clip links.",
    },
    "reddit": {
        "label": "Reddit",
        "kinds": ["short", "vod"],
        "discover": [
            {"method": "subreddit_top", "needs": None, "what": "top video posts in the format's subreddits (public feed, rate limited)"},
        ],
        "evidence": ["upvotes"],
        "links": True,
        "fit": {"gaming": 3, "sports": 3, "lifestyle": 2, "auto": 2, "irl": 2, "podcast": 1},
        "notes": "Great for surfacing what a community already found. Many posts are reposts: rights and duplicates matter.",
    },
    "x": {
        "label": "X",
        "kinds": ["short", "vod"],
        "discover": [
            {"method": "search", "needs": "x", "what": "recent post search (paid per post read)"},
        ],
        "evidence": [],
        "links": True,
        "fit": {"sports": 3, "gaming": 2, "podcast": 2, "irl": 2, "lifestyle": 1, "auto": 1},
        "notes": "Search costs credits. Pasted post links work without an account.",
    },
    "instagram": {
        "label": "Instagram",
        "kinds": ["short"],
        "discover": [],
        "evidence": [],
        "links": True,
        "fit": {"lifestyle": 3, "auto": 3, "sports": 2, "gaming": 1, "podcast": 2, "irl": 1},
        "notes": "No public search. Paste Reel links; many need a logged-in browser cookie file to fetch.",
    },
    "facebook": {
        "label": "Facebook",
        "kinds": ["short", "vod", "live"],
        "discover": [],
        "evidence": [],
        "links": True,
        "fit": {"lifestyle": 2, "sports": 2, "auto": 2, "gaming": 1, "podcast": 1, "irl": 1},
        "notes": "No public search. Paste video or Reel links.",
    },
    "tiktok": {
        "label": "TikTok",
        "kinds": ["short"],
        "discover": [],
        "evidence": [],
        "links": True,
        "fit": {"lifestyle": 3, "auto": 2, "sports": 2, "gaming": 2, "podcast": 1, "irl": 2},
        "notes": "No public search. Paste video links. Most carry a watermark: reuse risk.",
    },
}
checked = "2026-11-29"

ALL_KINDS = ("vod", "short", "live", "clip")


def default_platforms(category: str, min_fit: int = 2) -> list[str]:
    """Where research looks for a category when the recipe does not say."""
    return sorted((p for p, d in PLATFORMS.items() if d["fit"].get(category, 0) >= min_fit),
                  key=lambda p: -PLATFORMS[p]["fit"].get(category, 0))


def research_plan(recipe: dict, connected: set[str]) -> list[dict]:
    """Every (platform, method) research would run for this format, and what blocks it.

    status: ready | needs_setup (credentials missing) | links_only (no discovery exists)
    """
    wanted = recipe.get("sources", {}).get("platforms") or default_platforms(recipe["category"])
    kinds = set(recipe.get("sources", {}).get("kinds") or ALL_KINDS)
    plan = []
    for name in wanted:
        p = PLATFORMS.get(name)
        if not p:
            plan.append({"platform": name, "method": None, "status": "unknown_platform"})   # EC-PLAT-01
            continue
        if not kinds & set(p["kinds"]):
            plan.append({"platform": name, "method": None, "status": "no_matching_kind",
                         "detail": f"{p['label']} has {', '.join(p['kinds'])}; this format wants {', '.join(sorted(kinds))}"})
            continue
        if not p["discover"]:
            plan.append({"platform": name, "method": None, "status": "links_only", "detail": p["notes"]})
            continue
        for m in p["discover"]:
            ready = m["needs"] is None or m["needs"] in connected
            plan.append({"platform": name, "method": m["method"], "what": m["what"],
                         "status": "ready" if ready else "needs_setup", "needs": m["needs"]})
    return plan


def matrix() -> list[dict]:
    """For the UI and the assistant: one row per platform."""
    return [{"platform": k, "label": v["label"], "kinds": v["kinds"],
             "discovery": [m["what"] + (" (needs setup)" if m["needs"] else "") for m in v["discover"]]
             or ["links you paste only"],
             "evidence": v["evidence"], "best_for": [c for c, f in v["fit"].items() if f >= 3],
             "notes": v["notes"]} for k, v in PLATFORMS.items()]
