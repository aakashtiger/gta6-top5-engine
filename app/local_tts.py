"""Local structured writing, visual evidence and speech. No paid API fallback."""
from pathlib import Path

_speech = None

def speak(text, output, root, voice, speed=1.04):
    global _speech
    import soundfile as sf
    if _speech is None:
        from kokoro_onnx import Kokoro
        _speech = Kokoro(str(root/'models'/'kokoro-v1.0.onnx'), str(root/'models'/'voices-v1.0.bin'))
    samples, rate = _speech.create(text, voice=voice, speed=speed, lang='en-us')
    sf.write(str(output), samples, rate)
    return len(samples) / rate
