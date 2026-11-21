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
