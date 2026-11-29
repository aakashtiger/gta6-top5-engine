"""Recipes: the data that makes one engine produce many kinds of video.

category  -> e.g. "gaming", "podcast", "sports", "kitchen"
recipe    -> a subcategory inside a category, e.g. "gaming/top5-moments"
archetype -> the reusable shape a recipe extends ("ranked_list", "single_moment" ...)

A recipe only overrides what differs from its archetype. Durations are ranges
and advisory: the source decides the final length (user requirement: "not
fixed, could change basis source"). Hard gates live in `gates`.

Learned weight updates (learn.py) are stored as an overlay, never by editing the
shipped JSON, so a bad learning run can be rolled back by deleting the overlay.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

RECIPE_DIR = Path(__file__).parent / "recipes"

ARCHETYPES: dict[str, dict[str, Any]] = {
    # One standout moment, native audio, captions. The Opus-Clip-style output.
    "single_moment": {
        "items": {"min": 1, "max": 1},
        "clip_seconds": {"min": 12, "max": 60},
        "lead_seconds": 2.5, "tail_seconds": 1.2,
        "narration": "hook_only",
        "aspect": "9:16", "framing": "auto",
        "order": "score_desc",
        "target_seconds": {"min": 15, "max": 60},
    },
    # "Top N" countdown: N distinct events, one continuous cut each, best last.
    "ranked_list": {
        "items": {"min": 3, "max": 10, "default": 5},
        "clip_seconds": {"min": 6, "max": 18},
        "lead_seconds": 1.5, "tail_seconds": 1.0,
        "narration": "between_items",
        "aspect": "9:16", "framing": "auto",
        "order": "ascending_best_last",
        "target_seconds": {"min": 45, "max": 90},
    },
    # "N things you didn't know": narrated over continuous footage.
    "listicle": {
        "items": {"min": 3, "max": 7, "default": 5},
        "clip_seconds": {"min": 8, "max": 16},
        "lead_seconds": 1.0, "tail_seconds": 0.8,
        "narration": "wall_to_wall",
        "aspect": "9:16", "framing": "auto",
        "order": "best_first_and_last",
        "target_seconds": {"min": 55, "max": 75},
    },
    # Many short punchy moments from one long source (stream highlights).
    "highlight_reel": {
        "items": {"min": 4, "max": 30, "default": 8},
        "clip_seconds": {"min": 5, "max": 25},
        "lead_seconds": 2.0, "tail_seconds": 1.0,
        "narration": "none",
        "aspect": "16:9", "framing": "fit",
        "order": "chronological",
        "target_seconds": {"min": 120, "max": 900},
    },
    # Podcast / talking head: complete thought, sentence-bounded, no narration.
    "talking_clip": {
        "items": {"min": 1, "max": 1},
        "clip_seconds": {"min": 20, "max": 90},
        "lead_seconds": 0.3, "tail_seconds": 0.5,
        "narration": "none",
        "aspect": "9:16", "framing": "speaker",
        "order": "score_desc",
        "target_seconds": {"min": 20, "max": 90},
        "boundary": "sentence_strict",
    },
    # One continuous passage, narrator explains wall to wall.
    "explainer": {
        "items": {"min": 1, "max": 3},
        "clip_seconds": {"min": 30, "max": 80},
        "lead_seconds": 0.5, "tail_seconds": 0.8,
        "narration": "wall_to_wall",
        "aspect": "9:16", "framing": "auto",
        "order": "chronological",
        "target_seconds": {"min": 45, "max": 90},
    },
}

DEFAULTS: dict[str, Any] = {
    "signals": {  # fusion weights; learn.py nudges these per recipe
        "audio_excitement": 1.0,
        "scene_activity": 0.5,
        "heatmap": 1.2,
        "chat_velocity": 1.0,
        "speech_hook": 0.8,
        "speech_presence": 0.3,
    },
    "sources": {
        "platforms": ["youtube", "twitch", "reddit", "x", "instagram", "facebook"],
        "max_age_hours": None,         # None = evergreen
        "max_per_creator": 2,
        "max_per_source": 1,           # distinct events across a multi-item video
        "reject_compilations": True,
        "require_audio": True,
    },
    "captions": {
        "style": "pop",                # pop | karaoke | sentence | none
        "words_per_chunk": [1, 3],
        "max_chars": 14,
        "font": "Archivo Black", "size_ratio": 0.034,  # of output height
        "y_ratio": 0.62, "all_caps": True,
        "fill": "#FFFFFF", "highlight": "#FFE14D", "stroke_px": 10,
    },
    "voice": {"provider": "edge", "voice": "en-US-AndrewMultilingualNeural",
              "words_per_second": 3.0, "duck_gain": 0.25},
    "script": {"max_sentence_words": 18, "banned_phrases": ["and then", "without further ado",
               "let's dive in", "smash that like"], "hook_max_seconds": 3.0},
    "judge": {"rubric": "Is there a clear setup, a turn, and a visible payoff a stranger understands with sound off?",
              "min_score": 6.0, "shortlist_factor": 3},
    "gates": ["distinct_events", "no_mid_word_cut", "payoff_inside_window", "audio_present"],
    "research": {"queries": [], "sort": "views"},
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


class RecipeError(ValueError):
    pass


CHANNELS = {  # every evidence channel a moment type may weight (signals.py + evidence.py)
    "audio_excitement", "scene_activity", "heatmap", "chat_velocity", "speech_hook", "speech_presence",
    "claim", "demonstrative", "price", "topic_unit", "ocr_event", "ocr_text", "visual_novelty",
    "comment_marks", "audience_reach", "frame_caption",
}
SHAPES = {"payoff_late", "hook_early", "any"}


def load_catalog(recipe_dir: Path = RECIPE_DIR, overlay_dir: Path | None = None) -> dict[str, dict]:
    """Return {recipe_id: resolved_recipe}. recipe_id = 'category/slug'."""
    catalog: dict[str, dict] = {}
    for path in sorted(recipe_dir.glob("*.json")):
        pack = json.loads(path.read_text(encoding="utf-8-sig"))
        category = pack["category"]
        for raw in pack["recipes"]:
            rid = f"{category}/{raw['id']}"
            arche = raw.get("archetype")
            if arche not in ARCHETYPES:
                raise RecipeError(f"{rid}: unknown archetype {arche!r}")  # EC-RECIPE-01
            resolved = _merge(_merge(DEFAULTS, ARCHETYPES[arche]), pack.get("category_defaults", {}))
            resolved = _merge(resolved, raw)
            resolved["id"] = rid
            resolved["category"] = category
            resolved["category_label"] = pack.get("label", category)
            if overlay_dir:
                ov = overlay_dir / (rid.replace("/", "__") + ".json")
                if ov.exists():
                    resolved = _merge(resolved, json.loads(ov.read_text()))
            validate(resolved)
            catalog[rid] = resolved
    return catalog


def validate(r: dict) -> None:
    rid = r["id"]
    lo, hi = r["clip_seconds"]["min"], r["clip_seconds"]["max"]
    if lo <= 0 or hi < lo:
        raise RecipeError(f"{rid}: clip_seconds min/max invalid")      # EC-RECIPE-02
    if r["items"]["min"] > r["items"]["max"]:
        raise RecipeError(f"{rid}: items min > max")
    if r["narration"] not in {"none", "hook_only", "between_items", "wall_to_wall"}:
        raise RecipeError(f"{rid}: bad narration mode")
    if r["aspect"] not in {"9:16", "16:9", "1:1", "4:5"}:
        raise RecipeError(f"{rid}: bad aspect")
    if any(w < 0 for w in r["signals"].values()):
        raise RecipeError(f"{rid}: negative signal weight")             # EC-RECIPE-03
    for mt in r.get("moment_types", []):
        unknown = set(mt.get("weights", {})) - CHANNELS
        unknown |= set(mt.get("require_any", [])) - CHANNELS
        if unknown:
            raise RecipeError(f"{rid}/{mt.get('id')}: unknown channels {sorted(unknown)}")  # EC-RECIPE-04
        if mt.get("shape", "any") not in SHAPES or any(w < 0 for w in mt.get("weights", {}).values()):
            raise RecipeError(f"{rid}/{mt.get('id')}: bad shape or negative weight")


def tree(catalog: dict[str, dict]) -> dict[str, list[dict]]:
    """Category -> subcategories, for the UI picker and the MCP list tool."""
    out: dict[str, list[dict]] = {}
    for rid, r in catalog.items():
        out.setdefault(r["category"], []).append({
            "id": rid, "label": r.get("label", rid), "archetype": r["archetype"],
            "category_label": r.get("category_label", r["category"]), "aspect": r["aspect"],
            "moment_types": [{"id": m["id"], "label": m.get("label", m["id"])} for m in r.get("moment_types", [])],
            "summary": r.get("summary", ""),
            "target_seconds": r["target_seconds"], "items": r["items"],
        })
    return out
