import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import unittest
from moment_quality import evaluate,validate_selection

def event(source='one',**scores):
 return {'source':source,'quality':{'version':2,'scores':{'surprise':5,'payoff':5,'clarity':5,'novelty':4,'crop_readability':4,**scores},
       'setup':'Approaching a truck','payoff':'The truck vanishes','why_unexpected':'An obstacle disappears','audio_payoff_verified':True}}

class EditorialGates(unittest.TestCase):
 def test_high_reach_does_not_rescue_routine_driving(self):
  m=event(surprise=2,novelty=2);m['metrics']={'views':10000000}
  self.assertFalse(evaluate(m)['eligible'])
 def test_missing_audio_is_rejected(self):
  m=event();m['quality']['audio_payoff_verified']=False
  self.assertFalse(evaluate(m)['eligible'])
 def test_five_parts_of_one_upload_are_not_five_sources(self):
  with self.assertRaises(ValueError):validate_selection([event() for _ in range(5)])
 def test_distinct_unexpected_events_with_evidence_pass(self):
  validate_selection([event(str(i)) for i in range(5)])
 def test_missing_explanation_is_not_a_score_only_pass(self):
  m=event();m['quality']['payoff']=''
  self.assertFalse(evaluate(m)['eligible'])
