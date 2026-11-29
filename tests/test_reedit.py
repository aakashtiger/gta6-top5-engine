"""Explicit compilation re-edits retain five non-overlapping scenes and audio."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from reedit import prepare
from composition import narration_enabled,moment_script,checklist,crop_filter,checklist_top

class ReeditContract(unittest.TestCase):
    def test_contained_square_video_keeps_checklist_on_footage(self):
        self.assertEqual(checklist_top({'framing':'contain'},{'width':1080,'height':1080}),430)
        self.assertEqual(checklist_top({'framing':'contain','crop':[0,300,1080,1000]},{'width':1080,'height':1920}),470)
        self.assertEqual(checklist_top({'framing':'contain'},{'width':1080,'height':1920}),325)
    def test_contained_wide_video_moves_checklist_above_the_action(self):
        self.assertEqual(checklist_top({'framing':'contain'},{'width':1920,'height':1080}),391)
        self.assertGreaterEqual(checklist_top({'framing':'contain'},{'width':1920,'height':1080}),200)
    def test_source_crop_bounds_are_checked(self):
        self.assertEqual(crop_filter([0,300,1080,1000],{'width':1080,'height':1920}),'crop=1080:1000:0:300')
        with self.assertRaisesRegex(ValueError,'outside source'):crop_filter([0,1500,1080,1000],{'width':1080,'height':1920})
    def test_opening_precedes_first_clip_description_only(self):
        m={'narration':'Five. Speed barks at the alligator.'};config={'opening_narration':'Five wild alligator moments.'}
        self.assertEqual(moment_script(m,0,config),'Five wild alligator moments. Five. Speed barks at the alligator.')
        self.assertEqual(moment_script(m,1,config),m['narration'])
        self.assertEqual(m['narration'],'Five. Speed barks at the alligator.')
    def test_checklist_does_not_depend_on_narration_configuration(self):
        self.assertIn('Speed',checklist(0,moments=[{'rank':5,'name':'Speed'}]))
    def test_opening_only_narrates_first_scene(self):
        self.assertEqual([narration_enabled('opening_only',i) for i in range(5)],[True,False,False,False,False])
    def test_standard_mode_keeps_all_five_narrations(self):
        self.assertTrue(all(narration_enabled('each_moment',i) for i in range(5)))
    def spec(self):
        return {'source_file':'unused.mp4','crop':[0,0,1080,1000],
                'segments':[{'rank':i+1,'start':i*2,'end':i*2+2} for i in range(5)]}
    def reject(self,spec,message,has_audio=True):
        with patch('reedit.probe',return_value={'width':1080,'height':1920,'duration':30,'has_audio':has_audio}):
            with self.assertRaisesRegex(ValueError,message):prepare(spec,Path('unused'))
    def test_fewer_than_five_is_rejected(self):
        s=self.spec();s['segments'].pop();self.reject(s,'Exactly five')
    def test_overlapping_scenes_are_rejected(self):
        s=self.spec();s['segments'][1]['start']=1;self.reject(s,'overlap')
    def test_missing_source_audio_is_rejected(self):
        self.reject(self.spec(),'Original audio',False)
    def test_out_of_frame_crop_is_rejected(self):
        s=self.spec();s['crop'][2]=2000;self.reject(s,'outside source')

if __name__=='__main__':unittest.main()
