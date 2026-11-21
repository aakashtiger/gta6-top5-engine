"""Local, timed speech evidence. ASR is fallible and is not a factual source."""
import subprocess
import numpy as np
import imageio_ffmpeg

_model=None

def _load():
 global _model
 from whisper_runtime import load_local_whisper
 if _model is None:_model=load_local_whisper()
 return _model

def _audio(path,seconds):
 return np.frombuffer(subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-v','error','-i',str(path),'-t',str(seconds),'-vn','-ac','1','-ar','16000','-f','f32le','-'],capture_output=True,check=True).stdout,dtype=np.float32).copy()

def transcribe(path,seconds=180):
 model=_load()
 result=model.transcribe(_audio(path,seconds),language='en',fp16=False,temperature=0,condition_on_previous_text=False)
 return [{'start':s['start'],'end':s['end'],'text':s['text'].strip()} for s in result['segments']]

def words(path,seconds=180):
 """Word-level timings used only to place burned captions, never as evidence."""
 model=_load()
 result=model.transcribe(_audio(path,seconds),language='en',fp16=False,temperature=0,
                         condition_on_previous_text=False,word_timestamps=True)
 rows=[]
 for segment in result.get('segments') or []:
  for word in segment.get('words') or []:
   text=str(word.get('word') or '').strip()
   if text:rows.append({'start':round(float(word['start']),3),'end':round(float(word['end']),3),'text':text})
 return rows
