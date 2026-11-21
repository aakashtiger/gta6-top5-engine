"""One local narration implementation shared by all Top 5 themes."""
from pathlib import Path
import json
import wave
from local_tts import speak
from editor import run

from workspace import ROOT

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
    with wave.open(str(output)) as stream:return stream.getnframes()/stream.getframerate()
