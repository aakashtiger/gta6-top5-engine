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

def _audio_args(path,seconds,start=0.0):
 args=[imageio_ffmpeg.get_ffmpeg_exe(),'-v','error']
 # A chunk must actually be the chunk. Seeking before -i keeps it cheap, and the
 # caller adds `start` back to each segment so timestamps stay source-absolute.
 if start:args+=['-ss',str(float(start))]
 args+=['-i',str(path),'-t',str(seconds),'-vn','-ac','1','-ar','16000','-f','f32le','-']
 return args

def _audio(path,seconds,start=0.0):
 return np.frombuffer(subprocess.run(_audio_args(path,seconds,start),capture_output=True,check=True).stdout,dtype=np.float32).copy()

def transcribe(path,seconds=180,start=0.0):
 """Chunk ASR. Returned times are source-absolute: `start` is added to each segment."""
 model=_load()
 result=model.transcribe(_audio(path,seconds,start),language='en',fp16=False,temperature=0,condition_on_previous_text=False)
 return [{'start':float(s['start'])+float(start),'end':float(s['end'])+float(start),'text':s['text'].strip()} for s in result['segments']]

def words(path,seconds=180,start=0.0):
 """Word-level timings used only to place burned captions, never as evidence."""
 model=_load()
 result=model.transcribe(_audio(path,seconds,start),language='en',fp16=False,temperature=0,
                         condition_on_previous_text=False,word_timestamps=True)
 rows=[]
 for segment in result.get('segments') or []:
  for word in segment.get('words') or []:
   text=str(word.get('word') or '').strip()
   if text:rows.append({'start':round(float(word['start'])+float(start),3),'end':round(float(word['end'])+float(start),3),'text':text})
 return rows
