"""Narration scripts and text-to-speech.

Script rules are ported from gta6-top5-engine (storytelling.require_lint,
FIVE-THINGS-SPEC): no "and then", capped sentence length, hook inside 3 s,
and a word budget derived from the clip length so narration always fits.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .models import Word


class ScriptError(ValueError):
    pass


def word_budget(seconds: float, wps: float = 3.0, fill: float = 0.9) -> int:
    """How many words fit in `seconds` at `wps`, leaving breathing room."""
    return max(1, int(seconds * wps * fill))


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]


def lint(text: str, script_rules: dict, seconds: float | None = None, wps: float = 3.0) -> list[str]:
    """Return a list of problems; empty list means the line ships."""
    problems = []
    low = text.lower()
    for p in script_rules.get("banned_phrases", []):
        if p in low:
            problems.append(f"banned phrase: {p!r}")                     # EC-NARR-02
    cap = script_rules.get("max_sentence_words")
    if cap:
        for s in sentences(text):
            if len(s.split()) > cap:
                problems.append(f"sentence over {cap} words: {s[:40]}...")
    if seconds is not None and len(text.split()) > word_budget(seconds, wps, 1.0):
        problems.append(f"too long for {seconds:.1f}s ({len(text.split())} words)")  # EC-NARR-01
    if re.search(r"\b(subscribe|like and)\b", low):
        problems.append("call-to-action in narration")
    return problems


def even_word_timings(text: str, duration: float, offset: float = 0.0) -> list[Word]:
    """Fallback word timings when the TTS engine returns none."""
    toks = text.split()
    if not toks:
        return []
    weights = [max(1, len(t)) for t in toks]
    total = sum(weights)
    out, t = [], offset
    for tok, w in zip(toks, weights):
        d = duration * w / total
        out.append(Word(round(t, 3), round(t + d, 3), tok))
        t += d
    return out


class TTS(Protocol):
    def synth(self, text: str, out: Path) -> tuple[Path, list[Word]]: ...


@dataclass
class ToneTTS:
    """Offline stand-in for tests: a quiet tone lasting as long as speech would."""
    wps: float = 3.0

    def synth(self, text, out):
        dur = max(0.6, len(text.split()) / self.wps)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"sine=frequency=220:duration={dur:.2f}", "-af", "volume=0.3",
                        "-ar", "48000", str(out)], check=True)
        return out, even_word_timings(text, dur)


@dataclass
class EdgeTTS:
    """Free Microsoft neural voices via the `edge-tts` package, with word boundaries."""
    voice: str = "en-US-AndrewMultilingualNeural"
    rate: str = "+4%"

    def synth(self, text, out):
        import edge_tts  # optional dependency
        words: list[Word] = []

        async def go():
            comm = edge_tts.Communicate(text, self.voice, rate=self.rate)
            with open(out, "wb") as f:
                async for ch in comm.stream():
                    if ch["type"] == "audio":
                        f.write(ch["data"])
                    elif ch["type"] == "WordBoundary":
                        s = ch["offset"] / 1e7
                        words.append(Word(round(s, 3), round(s + ch["duration"] / 1e7, 3), ch["text"]))
        asyncio.run(go())
        return out, words


@dataclass
class ElevenLabsTTS:
    voice_id: str
    api_key: str = os.environ.get("ELEVENLABS_API_KEY", "")
    model: str = "eleven_multilingual_v2"

    def synth(self, text, out):
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{self.voice_id}/with-timestamps"
        req = urllib.request.Request(url, method="POST", headers={
            "xi-api-key": self.api_key, "Content-Type": "application/json"},
            data=json.dumps({"text": text, "model_id": self.model}).encode())
        with urllib.request.urlopen(req, timeout=120) as r:
            data = json.loads(r.read())
        import base64
        Path(out).write_bytes(base64.b64decode(data["audio_base64"]))
        al = data.get("alignment") or {}
        chars, starts, ends = al.get("characters", []), al.get("character_start_times_seconds", []), \
            al.get("character_end_times_seconds", [])
        words, cur, cs = [], "", None
        for ch, s, e in zip(chars, starts, ends):
            if ch.isspace():
                if cur:
                    words.append(Word(cs, e, cur))
                cur, cs = "", None
            else:
                cs = s if cs is None else cs
                cur += ch
                last_e = e
        if cur:
            words.append(Word(cs, last_e, cur))
        return out, words


def get_tts(cfg: dict) -> TTS:
    p = cfg.get("provider", "edge")
    if p == "tone":
        return ToneTTS(cfg.get("words_per_second", 3.0))
    if p == "elevenlabs":
        return ElevenLabsTTS(cfg["voice"])
    return EdgeTTS(cfg.get("voice", EdgeTTS.voice))


NARRATION_SYSTEM = """You write voice-over for short-form video. Spoken, plain, specific.
Rules: no "and then"; max {max_words} words per sentence; never claim what the frames
don't show; no calls to action; each line must fit its word budget exactly or under.
Return ONLY JSON: {{"hook": "...", "items": [{{"id": "...", "line": "..."}}]}}"""


def narration_prompt(recipe: dict, items: list[dict], params: dict) -> tuple[str, str]:
    sysmsg = NARRATION_SYSTEM.format(max_words=recipe["script"].get("max_sentence_words", 18))
    hook_tpl = recipe["script"].get("hook_template", "")
    user = json.dumps({
        "format": recipe.get("label"), "narration_mode": recipe["narration"],
        "hook_template": hook_tpl.format(**{**{"game": "", "topic": ""}, **params}) if hook_tpl else "",
        "items": items,  # [{id, label, transcript, judge_reason, seconds, word_budget}]
    }, ensure_ascii=False)
    return sysmsg, user
