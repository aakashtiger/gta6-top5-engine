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


# ------------------------------------------------------------------ user settings
AMOUNTS = {"none": "none", "hook": "hook_only", "light": "between_items", "full": "wall_to_wall"}
DEFAULT_SETTINGS = {
    "amount": "auto",      # auto (the format decides) | none | hook | light | full
    "speed": 1.0,          # 0.7 .. 1.5, multiplies speaking rate AND the word budget
    "tone": "",            # free text: "calm", "hype", "dry humour"...
    "language": "en",
    "voice": "",           # one voice for the whole video
    "voices": [],          # rotation: clip i uses voices[i % n] (two narrators alternating, etc.)
    "provider": "",        # force a provider; empty = from the voice
    "duck": None,          # original audio level under narration, 0..1; None = format default
    "cold_open": "auto",   # auto | on | off
}


class SettingsError(ValueError):
    pass


def validate_settings(changes: dict) -> dict:
    out = {}
    for k, v in changes.items():
        if k not in DEFAULT_SETTINGS:
            raise SettingsError(f"unknown narration setting {k!r}")                    # EC-NARR-04
        if k == "amount" and v not in ("auto", *AMOUNTS):
            raise SettingsError("amount must be auto, none, hook, light or full")
        if k == "speed":
            v = float(v)
            if not 0.7 <= v <= 1.5:
                raise SettingsError("speed must be between 0.7 and 1.5")               # EC-NARR-05
        if k == "duck" and v is not None:
            v = float(v)
            if not 0 <= v <= 1:
                raise SettingsError("duck must be between 0 and 1")
        if k == "voices":
            v = [str(x) for x in (v or []) if str(x).strip()]
        if k == "cold_open" and v not in ("auto", "on", "off"):
            raise SettingsError("cold_open must be auto, on or off")
        out[k] = v
    return out


def mode_for(recipe: dict, settings: dict) -> str:
    a = settings.get("amount", "auto")
    return recipe["narration"] if a == "auto" else AMOUNTS[a]


def wps_for(recipe: dict, settings: dict) -> float:
    return float(recipe["voice"].get("words_per_second", 3.0)) * float(settings.get("speed", 1.0))


def window_for(mode: str, start: float, end: float, action: float | None, hook_max: float = 3.0,
               is_hook: bool = False) -> float:
    """Seconds narration may occupy on a clip.

    light narration must END BEFORE THE ACTION so it never sits on the event's own
    payoff (gta6-top5-engine critic.plan_checks). EC-NARR-06
    """
    dur = end - start
    if is_hook or mode == "hook_only":
        return max(1.0, min(hook_max, dur))
    if mode == "between_items":
        lead = (action - start - 0.3) if action is not None else dur * 0.4
        return max(1.2, min(5.0, lead, dur - 0.5))
    return max(1.0, dur - 0.3)


# ------------------------------------------------------------------ script styles
STYLES: dict[str, str] = {
    "countdown": ("Countdown items. Each line names the rank and the moment in plain words, then stops so the "
                  "clip's own sound carries the payoff. Do not describe what the viewer is about to see in detail."),
    "lesson": ("Each line is a micro-story, not a feature announcement: CLAIM, SETUP (when/if), TURN (but/so/instead), "
               "CONSEQUENCE. First person, fallible ('I didn't know', 'turns out'). Use the real noun and number."),
    "product": ("Each line: name the product, say what it claims, say what the footage shows it doing, give the result. "
                "State a price only if it is in the allowed numbers. End on an honest verdict."),
    "explainer": ("One continuous explanation of what the frames show, in order. Add causality and stakes, never "
                  "describe the obvious. No gap longer than two seconds."),
    "commentary": ("One or two lines that add intent, expectation or stakes to the moment. Never describe what is "
                   "already visible. End before the payoff."),
    "sports_call": ("Call the play like a commentator setting it up: who, the situation, what is at stake. "
                    "Stop before the moment so the crowd and the original call carry it."),
}
ARCHETYPE_STYLE = {"ranked_list": "countdown", "listicle": "lesson", "explainer": "explainer",
                   "single_moment": "commentary", "highlight_reel": "commentary", "talking_clip": "commentary"}


def style_for(recipe: dict) -> str:
    st = recipe.get("script", {}).get("style")
    if st in STYLES:
        return st
    if recipe["category"] == "sports":
        return "sports_call"
    if recipe["category"] == "lifestyle" and recipe["archetype"] in ("listicle", "single_moment"):
        return "product"
    return ARCHETYPE_STYLE.get(recipe["archetype"], "commentary")


NARRATION_SYSTEM = """You write voice-over for short-form video. Spoken, plain, specific.
STYLE: {style}
RULES: never "and then"; at most {max_words} words per sentence; never claim what the frames do not
show; use only the numbers listed in allowed_numbers for that clip; no calls to action; no greetings;
each line must fit its word_budget (count the words); end on the consequence, not a summary.{tone}{language}
Return ONLY JSON: {{"hook": "...", "items": [{{"id": "...", "line": "..."}}]}}"""


def narration_prompt(recipe: dict, items: list[dict], params: dict, settings: dict | None = None,
                     mode: str | None = None) -> tuple[str, str]:
    settings = settings or {}
    tone = f"\nTONE: {settings['tone']}" if settings.get("tone") else ""
    lang = settings.get("language", "en")
    language = f"\nLANGUAGE: write in {lang}." if lang and lang != "en" else ""
    sysmsg = NARRATION_SYSTEM.format(style=STYLES[style_for(recipe)], tone=tone, language=language,
                                     max_words=recipe["script"].get("max_sentence_words", 18))
    hook_tpl = recipe["script"].get("hook_template", "")
    user = json.dumps({
        "format": recipe.get("label"), "narration_amount": mode or recipe["narration"],
        "hook_template": " ".join(hook_tpl.format(**{"game": "", "topic": "", "sport": "", "n": len(items),
                                                      **recipe.get("params", {}), **params}).split()) if hook_tpl else "",
        "items": items,
    }, ensure_ascii=False)
    return sysmsg, user


def fallback_line(style: str, ctx: dict) -> str:
    """A plain, honest line from what the judge and the watcher recorded. No model needed (EC-NARR-07)."""
    label = (ctx.get("label") or "").strip()
    clean_label = re.sub(r"^#\d+\s*", "", label)
    if style == "countdown":
        rank = ctx.get("rank")
        return ((f"Number {rank}. " if rank else "") + (clean_label[:1].upper() + clean_label[1:] + "." if clean_label else "")).strip()
    prod, les = ctx.get("product") or {}, ctx.get("lesson") or {}
    if style == "product" and prod.get("name"):
        bits = [prod["name"].rstrip(".") + ".", (prod.get("demo") or prod.get("claim") or "").rstrip(".") + ".",
                (prod.get("verdict") or "").rstrip(".") + "."]
        return " ".join(b for b in bits if b != ".")
    if style == "lesson" and les.get("how"):
        return " ".join(x.rstrip(".") + "." for x in (les.get("trigger", ""), les["how"], les.get("result", "")) if x)
    seen = (ctx.get("observation") or "").strip()
    if seen:
        return seen[:1].upper() + seen[1:].rstrip(".") + "."
    return (clean_label[:1].upper() + clean_label[1:] + ".") if clean_label else ""


def fit_text(text: str, max_words: int) -> tuple[str, bool]:
    """Fit to a word budget on sentence boundaries; hard-trim only a single over-long sentence (EC-NARR-08)."""
    if len(text.split()) <= max_words:
        return text, False
    kept: list[str] = []
    for sent in sentences(text):
        if len(" ".join(kept + [sent]).split()) > max_words:
            break
        kept.append(sent)
    if kept:
        return " ".join(kept), True
    words = text.split()[:max_words]
    return " ".join(words).rstrip(",;:") + ".", True


def strip_unproven_numbers(text: str, allowed: set[str]) -> tuple[str, list[str]]:
    """Drop sentences stating a number the clip neither shows nor says (claims.py). EC-NARR-09"""
    from .gates import numbers
    kept, dropped = [], []
    for sent in sentences(text):
        bad = [n for n in numbers(sent) if n not in allowed and not re.fullmatch(r"[1-9]|10", n)]
        (dropped if bad else kept).append(sent)
    return " ".join(kept), dropped


# ------------------------------------------------------------------ text to speech
class TTS(Protocol):
    def synth(self, text: str, out: Path, voice: str = "", speed: float = 1.0) -> tuple[Path, list[Word]]: ...


@dataclass
class ToneTTS:
    """Offline stand-in: a tone as long as the speech would be. Each voice gets its own pitch,
    so tests can tell voices apart."""
    wps: float = 3.0

    @staticmethod
    def pitch(voice: str) -> int:
        return 180 + (sum(voice.encode()) % 12) * 40 if voice else 220

    def synth(self, text, out, voice="", speed=1.0):
        dur = max(0.6, len(text.split()) / (self.wps * speed))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"sine=frequency={self.pitch(voice)}:duration={dur:.2f}", "-af", "volume=0.3",
                        "-ar", "48000", str(out)], check=True)
        return out, even_word_timings(text, dur)


@dataclass
class EdgeTTS:
    """Free Microsoft neural voices via the `edge-tts` package, with word boundaries."""
    voice: str = "en-US-AndrewMultilingualNeural"

    def synth(self, text, out, voice="", speed=1.0):
        import edge_tts  # optional dependency
        words: list[Word] = []
        rate = f"{round((speed - 1.0) * 100):+d}%"

        async def go():
            comm = edge_tts.Communicate(text, voice or self.voice, rate=rate)
            with open(out, "wb") as f:
                async for ch in comm.stream():
                    if ch["type"] == "audio":
                        f.write(ch["data"])
                    elif ch["type"] == "WordBoundary":
                        st = ch["offset"] / 1e7
                        words.append(Word(round(st, 3), round(st + ch["duration"] / 1e7, 3), ch["text"]))
        asyncio.run(go())
        return out, words


@dataclass
class ElevenLabsTTS:
    api_key: str = ""
    model: str = "eleven_multilingual_v2"

    def synth(self, text, out, voice="", speed=1.0):
        import base64
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice}/with-timestamps"
        req = urllib.request.Request(url, method="POST", headers={
            "xi-api-key": self.api_key or os.environ.get("ELEVENLABS_API_KEY", ""), "Content-Type": "application/json"},
            data=json.dumps({"text": text, "model_id": self.model,
                             "voice_settings": {"speed": max(0.7, min(1.2, speed))}}).encode())
        with urllib.request.urlopen(req, timeout=120) as r:
            data = json.loads(r.read())
        Path(out).write_bytes(base64.b64decode(data["audio_base64"]))
        al = data.get("alignment") or {}
        words, cur, cs, last_e = [], "", None, 0.0
        for ch, st, en in zip(al.get("characters", []), al.get("character_start_times_seconds", []),
                              al.get("character_end_times_seconds", [])):
            if ch.isspace():
                if cur:
                    words.append(Word(cs, last_e, cur))
                cur, cs = "", None
            else:
                cs = st if cs is None else cs
                cur += ch
                last_e = en
        if cur:
            words.append(Word(cs, last_e, cur))
        return out, words


@dataclass
class OpenAITTS:
    api_key: str = ""
    model: str = "gpt-4o-mini-tts"

    def synth(self, text, out, voice="", speed=1.0):
        req = urllib.request.Request("https://api.openai.com/v1/audio/speech", method="POST", headers={
            "Authorization": f"Bearer {self.api_key or os.environ.get('OPENAI_API_KEY', '')}",
            "Content-Type": "application/json"},
            data=json.dumps({"model": self.model, "voice": voice or "alloy", "input": text,
                             "speed": max(0.25, min(4.0, speed)), "response_format": "wav"}).encode())
        with urllib.request.urlopen(req, timeout=120) as r:
            Path(out).write_bytes(r.read())
        from .media import probe
        return out, even_word_timings(text, probe(out)["duration"])


@dataclass
class KokoroTTS:
    """Local, free. The original repo's house voice (af_heart). Needs `pip install kokoro soundfile`."""

    def synth(self, text, out, voice="", speed=1.0):
        import numpy as np
        import soundfile as sf
        from kokoro import KPipeline
        pipe = KPipeline(lang_code="a")
        audio = np.concatenate([a for _, _, a in pipe(text, voice=voice or "af_heart", speed=speed)])
        sf.write(str(out), audio, 24000)
        return out, even_word_timings(text, len(audio) / 24000)


def get_tts(provider: str, wps: float = 3.0, keys: dict | None = None) -> TTS:
    keys = keys or {}
    if provider == "tone":
        return ToneTTS(wps)
    if provider == "elevenlabs":
        return ElevenLabsTTS((keys.get("elevenlabs") or {}).get("api_key", ""))
    if provider == "openai":
        return OpenAITTS((keys.get("openai") or {}).get("api_key", ""))
    if provider == "kokoro":
        return KokoroTTS()
    return EdgeTTS()


def fit_audio(path: Path, words: list[Word], window: float, max_tempo: float = 1.25) -> tuple[list[Word], list[str]]:
    """If the voiced line overruns its window, speed it up a little; never more than max_tempo (EC-NARR-01)."""
    from .media import probe
    dur = probe(path)["duration"]
    if dur <= window * 1.02:
        return words, []
    tempo = min(max_tempo, dur / window)
    tmp = Path(path).with_suffix(".fit.wav")
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-af", f"atempo={tempo:.3f}", str(tmp)],
                       capture_output=True)
    if r.returncode != 0:
        return words, ["narration_overruns"]
    tmp.replace(path)
    words = [Word(round(w.start / tempo, 3), round(w.end / tempo, 3), w.text) for w in words]
    return words, (["narration_sped_up"] + (["narration_overruns"] if dur / tempo > window * 1.05 else []))
