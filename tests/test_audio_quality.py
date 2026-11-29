import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import tempfile,unittest
from pathlib import Path
import numpy as np
import soundfile as sf
from audio_quality import profile

class AudibleSource(unittest.TestCase):
 def test_track_with_silent_payoff_is_rejected(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'silent.wav';x=np.zeros((48000*4,2));x[:4800]=.1
   sf.write(p,x,48000)
   self.assertFalse(profile(p,start=1)['passed'])
 def test_phase_cancellation_is_rejected_for_phone_playback(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'phase.wav';x=.1*np.sin(2*np.pi*440*np.arange(48000)/48000)
   sf.write(p,np.column_stack([x,-x]),48000)
   self.assertFalse(profile(p)['passed'])
 def test_consistently_audible_stereo_passes(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'sound.wav';x=.1*np.sin(2*np.pi*440*np.arange(48000)/48000)
   sf.write(p,np.column_stack([x,x]),48000)
   self.assertTrue(profile(p)['passed'])
 def test_mp4_container_is_decoded_instead_of_rejected(self):
  import subprocess,imageio_ffmpeg
  with tempfile.TemporaryDirectory() as d:
   wav=Path(d)/'sound.wav';x=.1*np.sin(2*np.pi*440*np.arange(48000*3)/48000)
   sf.write(wav,np.column_stack([x,x]),48000)
   mp4=Path(d)/'sound.mp4'
   subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-v','error','-nostdin','-i',str(wav),
                   '-c:a','aac','-b:a','128k',str(mp4)],check=True)
   result=profile(mp4,start=1,end=2)
   self.assertTrue(result['passed'],result)
   self.assertAlmostEqual(result['duration'],1.0,delta=.05)
