"""Titles, descriptions and hashtags for each video, with source credits.

Rules from gta6-top5-engine REFERENCE-LEARNINGS and editorial/packaging.py:
  * a title is a sentence with a named subject and a stake ("He Said Bye Losers. Then This."),
    never a category ("GTA 6 CRAZY MOMENTS")
  * the feed shows about the first 125 characters of a caption; put the point there
  * credit every source creator; never claim what the footage does not show
A model writes them when one is available; otherwise a plain, honest fallback is built
from what the judge and watcher already recorded.
"""
from __future__ import annotations

import json
import re

GENERIC = re.compile(r"\b(crazy|insane|epic|best|funny|amazing)\s+(moments?|clips?|compilation)\b", re.I)
HASHTAG_COUNT = {"youtube": 3, "instagram": 5, "tiktok": 5, "x": 2, "facebook": 3, "reddit": 0}

SYSTEM = """You package short videos. Write a title, a description and hashtags.
Title: a sentence with a named subject and a stake, under {title_max} characters, no ALL CAPS,
no category labels like "crazy moments", no claim the clips do not show.
Description: the point in the first 125 characters, then one or two plain sentences.
Do not add credits; they are appended for you. Hashtags: {n_tags} specific ones, no '#'.
Return ONLY JSON: {{"title": "...", "description": "...", "hashtags": ["..."]}}"""


def credits(sources: list[dict]) -> str:
    seen, out = set(), []
    for s in sources:
        name = (s.get("creator") or "").strip()
        if name and name.lower() not in seen and s.get("rights") != "own":
            seen.add(name.lower())
            out.append(name)
    return ("Clips: " + ", ".join(out)) if out else ""


def lint_title(title: str, limit: int = 100) -> list[str]:
    probs = []
    if not title.strip():
        probs.append("empty title")
    if len(title) > limit:
        probs.append(f"title over {limit} characters")
    if GENERIC.search(title):
        probs.append("title is a category, not a sentence with a subject and a stake")   # EC-META-01
    if title.isupper() and len(title) > 12:
        probs.append("title is all caps")
    return probs


def fallback(recipe: dict, params: dict, items: list[dict], hook: str) -> dict:
    best = max(items, key=lambda i: i.get("score", 0)) if items else {}
    subject = (best.get("label") or "").strip(" #0123456789")
    seen = (best.get("happening") or best.get("judge") or "").strip().rstrip(".")
    title = hook.strip().rstrip(".") if hook and not GENERIC.search(hook) else ""
    if not title:
        title = seen[:1].upper() + seen[1:] if seen else subject or recipe.get("label", "New video")
    title = title[:95]
    lines = [re.sub(r"^#\d+\s*", "", i.get("label", "")).strip() for i in items]
    lines = [l for l in lines if l]                       # a bare rank ("#3") says nothing
    desc = (seen + ". " if seen and seen.lower() not in title.lower() else "") + \
           (" · ".join(l for l in lines if l) if len(lines) > 1 else "")
    per_param = ["".join(re.findall(r"[A-Za-z0-9]+", str(v))) for v in params.values() if str(v).strip()]
    tags = list(dict.fromkeys([t for t in per_param if 2 <= len(t) <= 30] + [recipe["category"]]))
    return {"title": title, "description": desc.strip(), "hashtags": [t for t in tags if t][:5]}


def build(recipe: dict, params: dict, items: list[dict], hook: str, sources: list[dict], llm=None,
          platform: str = "youtube") -> dict:
    out = None
    if llm is not None:
        try:
            from .judge import parse_json
            user = json.dumps({"format": recipe.get("label"), "topic": params, "opening_line": hook,
                               "clips": [{k: i.get(k) for k in ("label", "happening", "judge", "transcript")} for i in items]},
                              ensure_ascii=False)
            out = parse_json(llm.complete("metadata", SYSTEM.format(title_max=90, n_tags=HASHTAG_COUNT.get(platform, 3)),
                                          user, max_tokens=500))
            if lint_title(str(out.get("title", ""))):
                out = None                                    # EC-META-02 model wrote a bad title: use fallback
        except Exception:
            out = None
    out = out or fallback(recipe, params, items, hook)
    c = credits(sources)
    desc = str(out.get("description", "")).strip()
    out["description"] = (desc + ("\n\n" if desc and c else "") + c).strip()
    out["hashtags"] = [re.sub(r"[^A-Za-z0-9_]", "", str(t)) for t in out.get("hashtags", [])][:HASHTAG_COUNT.get(platform, 3) or 5]
    out["title"] = str(out["title"]).strip()[:100]
    out["problems"] = lint_title(out["title"])
    return out
