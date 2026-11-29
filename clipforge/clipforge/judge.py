"""LLM layer: model routing, providers, and the shortlist judge.

Division of labour (the fix for "okayish" output):
  signals/fusion  -> WHERE the moments are (cheap, exhaustive, deterministic)
  judge (vision)  -> WHETHER a shortlisted moment is good (expensive, few calls)
The judge sees a contact sheet of real frames plus the transcript, so it judges
footage, not titles.

Providers
  anthropic : Claude API (server-side; you pay; quality floor you control)
  openai    : any OpenAI-compatible endpoint (OpenAI, DeepSeek, OpenRouter)
  external  : no server call. Packets are handed to the user's own chat client
              (Claude/ChatGPT via MCP) which returns scores. Uses their subscription.
  heuristic : offline fallback, signal score only. Used in tests and on outages.
"""
from __future__ import annotations

import base64
import json
import os
import re
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .models import Candidate

# Which model does which job. Tuned for quality first; cost second.
# "effort" is a hint mapped onto each provider's reasoning/effort control.
ROUTING: dict[str, dict[str, str]] = {
    "research_plan":   {"model": "claude-sonnet-5-5", "effort": "medium"},  # query planning across platforms
    "transcript_scan": {"model": "claude-haiku-5-5",  "effort": "low"},     # bulk chunk tagging, high volume
    "storyboard":      {"model": "claude-opus-5-5",   "effort": "medium"},  # read a whole source, propose moments
    "frame_caption":   {"model": "claude-haiku-5-5",  "effort": "low"},     # describe sampled frames, high volume
    "watch":           {"model": "claude-sonnet-5-5", "effort": "low"},     # whole-source contact sheets -> observation log
    "vision_judge":    {"model": "claude-opus-5-5",   "effort": "high"},    # shortlist verdicts on frames
    "final_cut":       {"model": "claude-fable-5-2",  "effort": "high"},    # last pass over the whole timeline
    "narration":       {"model": "claude-fable-5-2",  "effort": "high"},    # voice-over scripts
    "metadata":        {"model": "claude-sonnet-5-5", "effort": "medium"},  # titles, descriptions, hashtags
    "caption_fix":     {"model": "claude-haiku-5-5",  "effort": "low"},     # ASR cleanup, names, slang
    "learning":        {"model": "claude-opus-5-5",   "effort": "high"},    # performance post-mortems
    "edit_intent":     {"model": "claude-sonnet-5-5", "effort": "low"},     # "replace clip 3 with something funnier"
}


def route(task: str, override: dict[str, dict[str, str]] | None = None) -> dict[str, str]:
    table = {**ROUTING, **(override or {})}
    if task not in table:
        raise KeyError(f"no route for task {task!r}")
    return table[task]


class LLM(Protocol):
    def complete(self, task: str, system: str, user: str, images: list[Path] | None = None,
                 max_tokens: int = 1200) -> str: ...


# ------------------------------------------------------------------ providers
def _post(url: str, headers: dict, body: dict, timeout: float = 120) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _b64(p: Path) -> str:
    return base64.b64encode(Path(p).read_bytes()).decode()


@dataclass
class AnthropicLLM:
    api_key: str = field(default_factory=lambda: os.environ.get("ANTHROPIC_API_KEY", ""))
    routing: dict | None = None
    base_url: str = "https://api.anthropic.com/v1/messages"

    def complete(self, task, system, user, images=None, max_tokens=1200):
        content: list[dict[str, Any]] = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": _b64(i)}}
            for i in (images or [])]
        content.append({"type": "text", "text": user})
        r = route(task, self.routing)
        data = _post(self.base_url, {"x-api-key": self.api_key, "anthropic-version": "2023-06-01",
                                     "content-type": "application/json"},
                     {"model": r["model"], "max_tokens": max_tokens, "system": system,
                      "messages": [{"role": "user", "content": content}]})
        return "".join(b.get("text", "") for b in data.get("content", []))


@dataclass
class OpenAICompatLLM:
    """OpenAI, DeepSeek, OpenRouter... Images sent only if the model supports vision."""
    base_url: str
    api_key: str
    model_map: dict[str, str]      # task -> model name on that provider
    vision: bool = True

    def complete(self, task, system, user, images=None, max_tokens=1200):
        parts: list[dict[str, Any]] = [{"type": "text", "text": user}]
        if self.vision:
            parts += [{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{_b64(i)}"}}
                      for i in (images or [])]
        model = self.model_map.get(task) or self.model_map["default"]
        data = _post(self.base_url.rstrip("/") + "/chat/completions",
                     {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                     {"model": model, "max_tokens": max_tokens,
                      "messages": [{"role": "system", "content": system},
                                   {"role": "user", "content": parts if self.vision else user}]})
        return data["choices"][0]["message"]["content"]


# ------------------------------------------------------------------ judge
JUDGE_SYSTEM = """You are a senior short-form video editor. You judge candidate clips
for a specific video format. You see a contact sheet (frames left-to-right, top-to-bottom
across the clip) and the clip transcript. Be harsh: most candidates should be rejected.
Answer ONLY with one JSON object, no prose, no code fences."""

JUDGE_TEMPLATE = """FORMAT: {label} ({archetype})
RUBRIC: {rubric}
CLIP: {duration:.1f}s from source "{title}" by {creator}
SIGNALS (what the detector heard/saw): {breakdown}
TRANSCRIPT: {transcript}

Return JSON:
{{"score": 0-10 number,
  "verdict": "keep" | "reject",
  "setup_visible": true|false,
  "payoff_visible": true|false,
  "needs_outside_context": true|false,
  "trim": {{"start_delta": seconds (-3..3, negative = start earlier), "end_delta": seconds (-3..3)}},
  "hook_line": "max 12 words, spoken in first 3 seconds, no clickbait lies",
  "label": "3-6 word name for this moment",
  "reason": "one sentence"}}"""


# Rubrics ported from gta6-top5-engine. The model fills the scorecard; CODE decides eligibility.
RUBRICS: dict[str, dict] = {
    # moment_quality.py v2: native-audio moments (Top 5, single moment, highlights)
    "moment": {
        "ask": ('"scores": {"surprise": 0-5, "payoff": 0-5, "clarity": 0-5, "novelty": 0-5, '
                '"crop_readability": 0-5}, "setup": "what is happening before", "payoff_text": '
                '"the visible consequence", "why_unexpected": "one sentence"'),
        "guide": ("surprise: unexpected reversal, absurd escalation or bizarre response; ordinary events max 2. "
                  "payoff: a visible or clearly audible consequence, not a caption's promise. "
                  "clarity: understandable without outside lore. novelty: distinctive; routine scenes max 2. "
                  "crop_readability: subjects and consequence visible together in the vertical frame."),
    },
    # STORYTELLING 7: 20-point story review for narrated items
    "story": {
        "ask": ('"story": {"q1_want": 0-2, "q2_turn": 0-2, "q3_setup_clear": 0-2, "q4_visible_change": 0-2, '
                '"q5_stake": 0-2, "q6_specific": 0-2, "q7_keeps_promise": 0-2, "q8_ends_on_consequence": 0-2, '
                '"q9_adds_meaning": 0-2, "q10_discovery": 0-2}'),
        "guide": ("A clip is a want, an obstacle, a turn and a visible change. If nothing changes it is footage, "
                  "not a story. Score 0 when absent, 1 when weak, 2 when clear."),
    },
    # lesson.py: teachable mechanics
    "lesson": {
        "ask": ('"lesson": {"trigger": "situation it solves", "how": "the method shown", "learned": "the takeaway", '
                '"result": "visible result", "why_not_obvious": "the wrong default", "applies_to": "when to use it"}'),
        "guide": "A lesson starts on the situation, shows the method, and keeps the result on screen. Mid-action starts teach nothing.",
    },
    # product.py: product roundups
    "product": {
        "ask": ('"product": {"name": "...", "claim": "what it claims to do", "demo": "what the footage shows it doing", '
                '"result": "visible result", "price_seen": "price as shown on screen, or empty", "verdict": "honest one-liner"}'),
        "guide": "Holding the box up is not a demonstration. A price the footage never shows cannot be asserted.",
    },
}
LESSON_FIELDS = ("trigger", "how", "learned", "result", "why_not_obvious", "applies_to")
PRODUCT_FIELDS = ("name", "claim", "demo", "result", "verdict")


def judge_mode(recipe: dict) -> str:
    if recipe.get("judge", {}).get("mode"):
        return recipe["judge"]["mode"]
    return {"listicle": "story", "explainer": "story", "talking_clip": "story"}.get(recipe["archetype"], "moment")


def evaluate(mode: str, v: dict) -> tuple[float, bool, list[str]]:
    """(score 0-10, eligible, reasons) from a filled scorecard (EC-JUDGE-06)."""
    why: list[str] = []
    if mode == "moment" and isinstance(v.get("scores"), dict):
        sc = {k: float(max(0, min(5, float(v["scores"].get(k, 0) or 0))))
              for k in ("surprise", "payoff", "clarity", "novelty", "crop_readability")}
        total = sum(sc.values())
        low = [k for k, x in sc.items() if x < 4]
        if total < 21:
            why.append(f"editorial total {total:.0f}/25 below 21")
        if low:
            why.append("below 4 on " + ", ".join(low))
        if not (v.get("setup") and v.get("payoff_text") and v.get("why_unexpected")):
            why.append("setup, payoff or why-unexpected not stated")
        return round(total / 2.5, 2), not why, why
    if mode in ("story", "lesson", "product") and isinstance(v.get("story"), dict):
        q = {k: int(max(0, min(2, int(float(x or 0))))) for k, x in v["story"].items()}
        total = sum(q.values())
        zeros = [k for k in ("q2_turn", "q4_visible_change", "q7_keeps_promise") if q.get(k, 0) == 0]
        if total < 14:
            why.append(f"story review {total}/20 below 14")
        if zeros:
            why.append("zero on " + ", ".join(zeros))
        score, ok = round(total / 2, 2), not why
    else:
        score, ok = float(v.get("score", 0)), v.get("verdict") == "keep"
    if mode == "lesson":
        miss = [f for f in LESSON_FIELDS if not str((v.get("lesson") or {}).get(f, "")).strip()]
        if miss:
            why.append("lesson missing " + ", ".join(miss))
            ok = False
    if mode == "product":
        miss = [f for f in PRODUCT_FIELDS if not str((v.get("product") or {}).get(f, "")).strip()]
        if miss:
            why.append("product missing " + ", ".join(miss))
            ok = False
    return score, ok, why


def build_packet(c: Candidate, recipe: dict, title: str, creator: str) -> dict:
    mode = judge_mode(recipe)
    rub = RUBRICS[mode]
    extra = (f"\nSCORECARD ({mode}): {rub['guide']}\nAlso include in the JSON: {rub['ask']}"
             + (f"\nTHE WATCHER SAW: {c.judge['happening'].get('observation', '')}" if c.judge.get("happening") else ""))
    return {
        "candidate_id": c.id,
        "mode": mode,
        "system": JUDGE_SYSTEM,
        "prompt": JUDGE_TEMPLATE.format(
            label=recipe.get("label", recipe["id"]), archetype=recipe["archetype"],
            rubric=recipe["judge"]["rubric"], duration=c.duration, title=title or "?",
            creator=creator or "?", breakdown=json.dumps(c.breakdown),
            transcript=(c.transcript[:1800] or "(no speech)")) + extra,
    }


def parse_json(text: str) -> dict:
    """Tolerant JSON extraction (EC-JUDGE-01: fences, prose, trailing commas)."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON object in model output")
    return json.loads(re.sub(r",\s*([}\]])", r"\1", m.group(0)))


def parse_verdict(text: str, mode: str = "basic") -> dict:
    v = parse_json(text)
    if mode != "basic" and any(isinstance(v.get(k), dict) for k in ("scores", "story", "lesson", "product")):
        score, ok, why = evaluate(mode, v)
        v["score"], v["verdict"], v["gate_reasons"] = score, "keep" if ok else "reject", why
    v["score"] = float(max(0, min(10, float(v.get("score", 0)))))
    if v.get("verdict") not in ("keep", "reject"):
        v["verdict"] = "keep" if v["score"] >= 6 else "reject"
    t = v.get("trim") or {}
    v["trim"] = {"start_delta": float(max(-3, min(3, float(t.get("start_delta", 0) or 0)))),
                 "end_delta": float(max(-3, min(3, float(t.get("end_delta", 0) or 0))))}
    if v.get("needs_outside_context"):
        v["score"] = min(v["score"], 4.0)            # EC-JUDGE-03 context-dependent clip
    return v


def apply_verdict(c: Candidate, v: dict, duration: float | None = None, signal_max: float = 1.0) -> Candidate:
    c.judge = v
    s = max(0.0, c.start + v["trim"]["start_delta"])
    e = c.end + v["trim"]["end_delta"]
    if duration:
        e = min(e, duration)
    if e - s >= 3.0 and s < c.peak < e:              # EC-JUDGE-04 never trim the payoff out
        c.start, c.end = round(s, 2), round(e, 2)
    sig = c.score / signal_max if signal_max > 0 else 0
    c.score = round(0.4 * sig + 0.6 * v["score"] / 10.0, 4)
    if v["verdict"] == "reject":
        c.flags.append("judge_reject")
    return c


def judge_candidates(cands: list[Candidate], recipe: dict, llm: LLM | None, sources: dict,
                     sheets: dict[str, Path] | None = None) -> list[Candidate]:
    """Score a shortlist. On any provider failure, keep the signal score and flag it."""
    smax = max((c.score for c in cands), default=1.0) or 1.0
    for c in cands:
        src = sources.get(c.source_id)
        if "score" in c.judge:
            continue                                     # EC-JUDGE-05 already judged: don't pay twice
        if llm is None:
            c.flags.append("unjudged")
            continue
        pkt = build_packet(c, recipe, getattr(src, "title", ""), getattr(src, "creator", ""))
        img = [sheets[c.id]] if sheets and c.id in sheets else None
        try:
            v = parse_verdict(llm.complete("vision_judge", pkt["system"], pkt["prompt"], img), pkt["mode"])
            apply_verdict(c, v, getattr(src, "duration", None), smax)
        except Exception as e:                           # EC-JUDGE-02 provider down / bad output
            c.flags.append(f"judge_error:{type(e).__name__}")
    return cands
