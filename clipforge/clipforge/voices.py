"""Narration voices: a catalog across providers, and how a voice is chosen per clip.

Voice choice order for a clip: the clip's own override -> the project's rotation list
(clip index picks from it, so a Top 5 can alternate two narrators) -> the project
voice -> the format's default voice.
"""
from __future__ import annotations

# Curated starting set. `live()` asks the provider for its full current list when possible.
CATALOG: list[dict] = [
    {"provider": "edge", "id": "en-US-AndrewMultilingualNeural", "name": "Andrew", "gender": "male", "locale": "en-US", "style": "warm, confident"},
    {"provider": "edge", "id": "en-US-BrianMultilingualNeural", "name": "Brian", "gender": "male", "locale": "en-US", "style": "casual, youthful"},
    {"provider": "edge", "id": "en-US-AvaMultilingualNeural", "name": "Ava", "gender": "female", "locale": "en-US", "style": "bright, expressive"},
    {"provider": "edge", "id": "en-US-EmmaMultilingualNeural", "name": "Emma", "gender": "female", "locale": "en-US", "style": "friendly, clear"},
    {"provider": "edge", "id": "en-US-GuyNeural", "name": "Guy", "gender": "male", "locale": "en-US", "style": "newsreader"},
    {"provider": "edge", "id": "en-US-AriaNeural", "name": "Aria", "gender": "female", "locale": "en-US", "style": "energetic"},
    {"provider": "edge", "id": "en-GB-RyanNeural", "name": "Ryan", "gender": "male", "locale": "en-GB", "style": "British, lively"},
    {"provider": "edge", "id": "en-GB-SoniaNeural", "name": "Sonia", "gender": "female", "locale": "en-GB", "style": "British, composed"},
    {"provider": "edge", "id": "en-AU-WilliamNeural", "name": "William", "gender": "male", "locale": "en-AU", "style": "Australian"},
    {"provider": "edge", "id": "en-IN-PrabhatNeural", "name": "Prabhat", "gender": "male", "locale": "en-IN", "style": "Indian English"},
    {"provider": "edge", "id": "en-IN-NeerjaNeural", "name": "Neerja", "gender": "female", "locale": "en-IN", "style": "Indian English"},
    {"provider": "edge", "id": "hi-IN-MadhurNeural", "name": "Madhur", "gender": "male", "locale": "hi-IN", "style": "Hindi"},
    {"provider": "edge", "id": "hi-IN-SwaraNeural", "name": "Swara", "gender": "female", "locale": "hi-IN", "style": "Hindi"},
    {"provider": "edge", "id": "es-MX-JorgeNeural", "name": "Jorge", "gender": "male", "locale": "es-MX", "style": "Spanish (Mexico)"},
    {"provider": "edge", "id": "es-ES-ElviraNeural", "name": "Elvira", "gender": "female", "locale": "es-ES", "style": "Spanish (Spain)"},
    {"provider": "kokoro", "id": "af_heart", "name": "Heart", "gender": "female", "locale": "en-US", "style": "bright (the original house voice, runs locally)"},
    {"provider": "kokoro", "id": "am_michael", "name": "Michael", "gender": "male", "locale": "en-US", "style": "local"},
    {"provider": "openai", "id": "alloy", "name": "Alloy", "gender": "neutral", "locale": "multi", "style": "balanced"},
    {"provider": "openai", "id": "onyx", "name": "Onyx", "gender": "male", "locale": "multi", "style": "deep"},
    {"provider": "openai", "id": "nova", "name": "Nova", "gender": "female", "locale": "multi", "style": "bright"},
    {"provider": "tone", "id": "tone-a", "name": "Test tone A", "gender": "neutral", "locale": "none", "style": "offline placeholder"},
    {"provider": "tone", "id": "tone-b", "name": "Test tone B", "gender": "neutral", "locale": "none", "style": "offline placeholder"},
]
NEEDS = {"edge": "pip install edge-tts (free, online)", "kokoro": "pip install kokoro (local, free)",
         "openai": "OpenAI API key in Connections", "elevenlabs": "ElevenLabs API key in Connections", "tone": None}


def provider_ready(provider: str, connected: set[str]) -> bool:
    if provider == "tone":
        return True
    if provider == "edge":
        try:
            import edge_tts  # noqa: F401
            return True
        except Exception:
            return False
    if provider == "kokoro":
        try:
            import kokoro  # noqa: F401
            return True
        except Exception:
            return False
    return provider in connected


def catalog(connected: set[str] | None = None, language: str | None = None) -> list[dict]:
    connected = connected or set()
    out = []
    for v in CATALOG:
        if language and v["locale"] not in ("multi", "none") and not v["locale"].lower().startswith(language.lower()) \
                and "Multilingual" not in v["id"]:
            continue
        out.append({**v, "ready": provider_ready(v["provider"], connected), "needs": NEEDS.get(v["provider"])})
    return out


def find(voice_id: str) -> dict | None:
    return next((v for v in CATALOG if v["id"] == voice_id), None)


def provider_of(voice_id: str, default: str = "edge") -> str:
    v = find(voice_id)
    if v:
        return v["provider"]
    if voice_id.startswith("tone"):
        return "tone"
    return default            # unknown ids are passed through to the default provider (e.g. an ElevenLabs voice id)


def pick(item_voice: str, index: int, settings: dict, recipe_voice: dict) -> tuple[str, str]:
    """(provider, voice_id) for one clip (EC-VOICE-01)."""
    rotation = [v for v in settings.get("voices") or [] if v]
    vid = item_voice or (rotation[index % len(rotation)] if rotation else "") or settings.get("voice") \
        or recipe_voice.get("voice", "en-US-AndrewMultilingualNeural")
    prov = settings.get("provider") or provider_of(vid, recipe_voice.get("provider", "edge"))
    return prov, vid
