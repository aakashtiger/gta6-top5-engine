import sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import clip_batches
from composition import build,build_single,layout_for,checklist_top
from top5_engine import write,ROOT

class SeparateClipContract(unittest.TestCase):
    def test_own_published_clip_does_not_block_remaining_batch(self):
        rows=[{'clip_batch':'current','moments':[{'event_key':'this-batch-event'}]},{'id':'older','moments':[{'event_key':'older-event'}]}]
        self.assertEqual(clip_batches.historical_events(rows,'current'),{'older-event'})
    def test_top5_entry_still_rejects_one_moment(self):
        with self.assertRaisesRegex(ValueError,'exactly five'):build(Path('unused'),[{}],{})
    def test_separate_single_entry_selects_explicit_single_format(self):
        m={'source':'a'};s={'file':'actual-source'}
        with patch('composition._build') as renderer:
            build_single('project',m,s,title='SCOOTER KARMA')
            self.assertEqual(renderer.call_args.kwargs['single'],True)
            self.assertEqual(renderer.call_args.args[1],[m])
    def test_batch_does_not_complete_with_four_events(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'.render-temp') as t:
            p=Path(t);write(p/'batch.json',{'mode':'single_clip_batch','target_count':5,'clips':[{'id':str(i),'event_key':str(i)} for i in range(4)]})
            with self.assertRaisesRegex(ValueError,'exactly five'):clip_batches.validate(p)
    def test_duplicate_event_rejected_before_media_build(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'.render-temp') as t:
            p=Path(t);write(p/'batch.json',{'mode':'single_clip_batch','target_count':5,'clips':[{'id':str(i),'event_key':'same'} for i in range(5)]})
            with self.assertRaisesRegex(ValueError,'distinct'):clip_batches.validate(p)
    def test_streamer_capture_defaults_to_top_bottom_split(self):
        self.assertEqual(layout_for({'face_crop':[0,460,390,240]}),'split')
        self.assertEqual(checklist_top({'face_crop':[0,460,390,240]},{'width':1920,'height':1080}),1000)
    def test_gameplay_only_capture_stays_full_frame(self):
        self.assertEqual(layout_for({}),'full')
        self.assertEqual(checklist_top({},{'width':1920,'height':1080}),325)
    def test_single_best_batch_has_one_target_post_pair(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'.render-temp') as t:
            p=Path(t);write(p/'batch.json',{'mode':'single_best','target_count':1,'clips':[]})
            with self.assertRaisesRegex(ValueError,'exactly one'):clip_batches.validate(p)
    def test_standalone_contract_spans_thirty_to_sixty_seconds(self):
        settings=clip_batches.read(ROOT/'top5'/'settings.json')
        self.assertEqual(settings['single_clip_seconds'],[30,60])
    def test_native_only_clip_disables_narration_for_the_whole_render(self):
        clip={'source':'a','narration':'','payoff_window':[0,3]}
        cold={'source':'a','cuts':[[0,3]],'narration':'','narration_offset':.06,'focus':50,'framing':'cover'}
        with patch('clip_batches.style_reference.cold_open_window',return_value=[0,3]):
            config=clip_batches.standalone_config({**clip,'native_only':True})
        self.assertEqual(config['narration_mode'],'source_only')
        self.assertEqual(config['cold_open']['narration'],'')
    def test_narrated_standalone_keeps_the_single_opening_line(self):
        clip={'source':'a','narration':'He said bye losers then this','payoff_window':[0,3]}
        with patch('clip_batches.style_reference.cold_open_window',return_value=[0,3]):
            config=clip_batches.standalone_config(clip)
        self.assertEqual(config['narration_mode'],'opening_only')
        self.assertEqual(config['cold_open']['narration'],'He said bye losers then this')
    def test_fetch_records_one_source_per_url(self):
        def fake(action,url,folder=None,start=None,end=None):
            if action=='metadata':
                return {'id':'abc','title':'clip','timestamp':1795311436,'duration':30,
                        'view_count':1234,'uploader':'someone','channel':'chan'}
            target=Path(folder)/'source-av.mp4'
            target.write_bytes(b'not really a video but a real file')
            return {'file':str(target),'width':1920,'height':1080,'duration':30.0,'has_audio':True}
        with tempfile.TemporaryDirectory(dir=ROOT/'.render-temp') as t, \
                patch('media_tools.bounded',side_effect=fake):
            p=Path(t);write(p/'batch.json',{'mode':'single_best','target_count':1,'sources':[],'clips':[]})
            first=clip_batches.add_source(p,'https://www.twitch.tv/x/clip/One','twitch','creator')
            again=clip_batches.add_source(p,'https://www.twitch.tv/x/clip/One','twitch','creator')
            self.assertEqual(first['id'],again['id'])
            self.assertEqual(len(clip_batches.read(p/'batch.json')['sources']),1)
            self.assertEqual(first['creator'],'creator')

if __name__=='__main__':unittest.main()
