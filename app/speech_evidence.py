"""Local, timed speech evidence. ASR is fallible and is not a factual source."""
import subprocess
import numpy as np
import imageio_ffmpeg

_model=None
def transcribe(path,seconds=180):
 global _model
 from whisper_runtime import load_local_whisper
 if _model is None:
  _model=load_local_whisper()
 raw=subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-v','error','-i',str(path),'-t',str(seconds),'-vn','-ac','1','-ar','16000','-f','f32le','-'],capture_output=True,check=True).stdout
 result=_model.transcribe(np.frombuffer(raw,dtype=np.float32).copy(),language='en',fp16=False,temperature=0,condition_on_previous_text=False)
 return [{'start':s['start'],'end':s['end'],'text':s['text'].strip()} for s in result['segments']]
