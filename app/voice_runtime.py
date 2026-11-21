"""One local narration implementation shared by all Top 5 themes."""
from pathlib import Path
import json
import os
import re
import subprocess
import wave
from local_tts import speak
from editor import run

from workspace import ROOT


def integrated_lufs(path):
    """Read the gated integrated loudness FFmpeg reports for a finished voice track."""
    result = subprocess.run(
        [str(ROOT / 'runtime-bin/ffmpeg.exe'), '-hide_banner', '-nostats', '-i', str(path),
         '-af', 'ebur128=framelog=quiet', '-f', 'null', 'NUL' if os.name == 'nt' else '/dev/null'],
        capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=300)
    values = re.findall(r'I:\s*(-?\d+(?:\.\d+)?) LUFS', result.stderr)
    return float(values[-1]) if values else None


def reach_target(path, target):
    """Finish loudness normalisation when the true-peak ceiling blocked single-pass loudnorm.

    Single-pass loudnorm stops once it reaches its peak limit, which can leave a quiet,
    peaky line several LU under the house target. A limited gain pass closes that gap
    without exceeding the -2 dBFS true-peak ceiling.
    """
    measured = integrated_lufs(path)
    if measured is None or target - measured <= 0.4:
        return measured
    gain = round(target - measured, 2)
    temp = path.with_name(path.stem + '-target.wav')
    run([ROOT / 'runtime-bin/ffmpeg.exe', '-y', '-v', 'error', '-i', path, '-af',
         f'volume={gain}dB,alimiter=limit=0.794:attack=5:release=60:level=0:latency=1',
         '-ar', '48000', '-ac', '2', temp])
    temp.replace(path)
    return integrated_lufs(path)


def narrate(text,output,raw=None,settings=None):
    output=Path(output);output.parent.mkdir(parents=True,exist_ok=True)
    raw=Path(raw) if raw else output.with_name(output.stem+'-raw.wav')
    settings=settings or json.loads((ROOT/'house-style.json').read_text(encoding='utf-8-sig'))['voice']
    speak(text,raw,ROOT,settings['name'],speed=settings.get('speed',1.04))
    pitch=settings.get('pitch_ratio',1.0)
    filters=(f'asetrate=24000*{pitch},aresample=48000,atempo={1/pitch},'
             f'highpass=f={settings.get("highpass_hz",160)},'
             f'equalizer=f=350:t=q:w=1:g={settings.get("low_mid_cut_db",-5)},'
             f'treble=g={settings.get("presence_db",3)}:f=3000,'
             f'loudnorm=I={settings.get("target_lufs",-13)}:TP=-2:LRA=5')
    run([ROOT/'runtime-bin/ffmpeg.exe','-y','-v','error','-i',raw,'-af',filters,'-ar','48000','-ac','2',output])
    reach_target(output,float(settings.get('target_lufs',-13)))
    with wave.open(str(output)) as stream:return stream.getnframes()/stream.getframerate()
