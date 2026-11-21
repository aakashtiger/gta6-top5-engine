import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
"""Offline lifecycle/contract tests. Dummy media is confined to temporary fixtures."""
from datetime import datetime,timezone,timedelta
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import top5

REAL_ROOT=top5.ROOT

class PortableTop5(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=REAL_ROOT/'.render-temp');self.root=Path(self.temp.name)
        (self.root/'top5').mkdir();shutil.copy2(REAL_ROOT/'top5/settings.json',self.root/'top5/settings.json');shutil.copy2(REAL_ROOT/'top5/AI_START_HERE.txt',self.root/'top5/AI_START_HERE.txt')
        top5.write(self.root/'top5/research-settings.json',{})
        self.paths=patch.multiple(top5,ROOT=self.root,RUNS=self.root/'outputs/top5',HISTORY=self.root/'data/history.json',CONFIG=self.root/'top5/settings.json');self.paths.start()
        self.probe=patch.object(top5,'probe',return_value={'has_audio':True});self.probe_mock=self.probe.start()
        self.p=top5.new('crazy');self.populate()

    def tearDown(self):self.probe.stop();self.paths.stop();self.temp.cleanup()

    def populate(self):
        d=top5.read(self.p/'episode.json');stamp=top5.now();sources=[];moments=[]
        for i,rank in enumerate([5,4,3,2,1]):
            file=self.p/f'test-only-{i}.mp4';file.write_bytes(b'NOT REAL MEDIA: fixture '+str(i).encode());sha=top5.digest(file);source_id='source'+str(i)
            sources.append({'id':source_id,'url':f'https://www.youtube.com/watch?v=video{i:06d}','platform':'youtube','creator':'Test Creator '+str(i),'file':str(file),'sha256':sha,'duration':20,'has_audio':True,'content_type':'gameplay','streamer':False,'published_at':(datetime.now(timezone.utc)-timedelta(hours=4)).isoformat(),'metrics':{'views':100000,'observed_at':stamp},'provenance':{'type':'original_gameplay','evidence':'Test fixture: primary capture only.'},'game_verification':{'status':'verified','game':'GTA6','evidence':'Test fixture: GTA 6 frames reviewed.'},'reuse_basis':{'type':'test_fixture','reference':'Test data only, not a copyright grant.'}})
            evidence=self.p/'source-evidence'/source_id;evidence.mkdir(parents=True);(evidence/'frames.jpg').write_bytes(b'test-only frame fixture')
            top5.write(evidence/'inspection.json',{'source':source_id,'source_sha256':sha,'start':0,'end':20})
            moments.append({'rank':rank,'name':'Test moment '+str(rank),'source':source_id,'event_key':'test-event-'+str(i),'start':0,'end':10,'payoff_window':[5,9],'narration':'Number '+str(rank)+'. Test only.','focus':50,'theme_fit':5,'inspection':str(evidence),'visual_observation':'Test fixture observation, not real content.','quality':{'version':2,'scores':dict.fromkeys(['surprise','payoff','clarity','novelty','crop_readability'],5),'setup':'Test setup','payoff':'Test payoff','why_unexpected':'Test reversal','audio_payoff_verified':True}})
        d.update(sources=sources,moments=moments);top5.write(self.p/'episode.json',d)
        top5.write(self.p/'research.json',{'platforms':{x:{'status':'checked','checked_at':stamp,'urls':['https://example.com/'+x],'detail':'TEST FIXTURE: no live research claimed.'} for x in top5.PLATFORMS}})

    def save(self,d):top5.write(self.p/'episode.json',d)
    def load(self):return top5.read(self.p/'episode.json')

    def ready_fixture(self):
        project=self.p/'project';project.mkdir();(project/'short.mp4').write_bytes(b'TEST EXPORT NOT VIDEO');sha=top5.digest(project/'short.mp4')
        top5.write(project/'audio-review.json',{'passed':True,'export_sha256':sha})
        top5.write(self.p/'state.json',{'status':'needs_visual_review','input_sha256':top5.digest(self.p/'episode.json'),'render_fingerprint':top5.render_fingerprint()})
        report=self.p/'test-review.json';top5.write(report,{'passed':True,'export_sha256':sha,'scenes':[{'rank':r,'observation':'Test observation.'} for r in [5,4,3,2,1]]});top5.review(self.p,report)
        evidence=self.p/'test-confirmation.jpg';evidence.write_bytes(b'CONFIRMATION FIXTURE');return evidence

    def test_valid_contract_has_exactly_five(self):self.assertTrue(top5.validate(self.p)['passed'])
    def test_resume_does_not_create_another_episode(self):self.assertEqual(top5.new().name,self.p.name)
    def test_rotation_avoids_recent_three_themes(self):
        config=top5.read(top5.CONFIG);rows=[{'theme':t} for t in ['crazy','npc-roasts','physics']]
        self.assertNotIn(top5.next_theme(config,rows)['id'],[r['theme'] for r in rows])
    def test_extra_episode_rotates_actual_theme(self):self.assertNotEqual(top5.read(top5.new(extra=True)/'episode.json')['theme'],'crazy')
    def test_same_episode_not_counted_twice_in_history(self):
        top5.archive(self.p);self.assertEqual(len([r for r in top5.used_rows() if r['id']==self.p.name]),1)
    def test_four_clips_never_export_as_top_five(self):
        d=self.load();d['moments'].pop();self.save(d)
        with self.assertRaisesRegex(ValueError,'FIVE'):top5.validate(self.p)
    def test_user_supplied_mode_requires_explicit_source_instructions(self):
        d=self.load();d['selection_mode']='user_supplied';d['selection_instruction']='Use the five supplied videos.';self.save(d)
        with self.assertRaisesRegex(ValueError,'explicit source selections'):top5.validate(self.p)
    def test_user_supplied_mode_does_not_fabricate_cross_platform_research(self):
        d=self.load();d.update(selection_mode='user_supplied',selection_instruction='Use these five exact videos.')
        for s in d['sources']:s['selection_override']={'requested_by':'user','instruction':'Use these five exact videos.'}
        self.save(d);top5.write(self.p/'research.json',{'platforms':{}})
        self.assertTrue(top5.validate(self.p)['passed'])
    def test_order_and_narration_numerals_match(self):
        d=self.load();d['moments'][0]['narration']='Number two. Wrong rank.';self.save(d)
        with self.assertRaisesRegex(ValueError,'numeral'):top5.validate(self.p)
    def test_duplicate_repost_event_is_rejected(self):
        d=self.load();d['moments'][1]['event_key']=d['moments'][0]['event_key'];self.save(d)
        with self.assertRaisesRegex(ValueError,'event key'):top5.validate(self.p)
    def test_previously_used_source_is_rejected(self):
        d=self.load();top5.write(top5.HISTORY,{'episodes':[{'id':'prior','theme':'crazy','sources':[d['sources'][0]],'moments':[]}]})
        with self.assertRaisesRegex(ValueError,'already used'):top5.validate(self.p)
    def test_youtube_and_instagram_aliases_canonicalize(self):
        self.assertEqual(top5.canonical('https://youtu.be/video000000'),top5.canonical('https://www.youtube.com/shorts/video000000'))
        self.assertEqual(top5.canonical('https://www.instagram.com/aakashtiger10/reel/ABC/'),top5.canonical('https://www.instagram.com/p/ABC/'))
    def test_freshness_cannot_be_invented(self):
        d=self.load();d['sources'][0]['published_at']=None;self.save(d)
        with self.assertRaisesRegex(ValueError,'fresh dated traction'):top5.validate(self.p)
    def test_user_exception_must_reference_an_actual_instruction(self):
        d=self.load();d['sources'][0].update(published_at=None,selection_override={'requested_by':'agent','instruction':'I want it'});self.save(d)
        with self.assertRaises(ValueError):top5.validate(self.p)
    def test_low_traction_not_rescued_by_editorial_scores(self):
        d=self.load();d['sources'][0]['metrics']['views']=1;self.save(d)
        with self.assertRaisesRegex(ValueError,'traction'):top5.validate(self.p)
    def test_single_subject_episode_can_use_one_performer(self):
        d=self.load();d.update(single_subject='IShowSpeed',single_subject_reason='User asked for one creator')
        for s in d['sources']:s['performer']='IShowSpeed'
        self.save(d);self.assertTrue(top5.validate(self.p)['passed'])
    def test_single_subject_rejects_a_different_performer(self):
        d=self.load();d.update(single_subject='IShowSpeed',single_subject_reason='User asked for one creator')
        for s in d['sources']:s['performer']='IShowSpeed'
        d['sources'][0]['performer']='Someone Else';self.save(d)
        with self.assertRaisesRegex(ValueError,'single subject'):top5.validate(self.p)
    def test_single_subject_needs_a_reason(self):
        d=self.load();d['single_subject']='IShowSpeed'
        for s in d['sources']:s['performer']='IShowSpeed'
        self.save(d)
        with self.assertRaisesRegex(ValueError,'why one performer'):top5.validate(self.p)
    def test_single_platform_scope_covers_only_that_platform(self):
        d=self.load()
        for s in d['sources']:s['platform']='twitch'
        self.save(d)
        top5.write(self.p/'research.json',{'platform_scope':['twitch'],'platforms':{'twitch':{'status':'checked','checked_at':top5.now(),'urls':['https://www.twitch.tv/directory/category/grand-theft-auto-vi/clips?range=24hr'],'detail':'TEST FIXTURE: Twitch-only research.'}}})
        self.assertTrue(top5.validate(self.p)['passed'])
    def test_pending_platform_is_not_claimed_researched(self):
        r=top5.read(self.p/'research.json');r['platforms']['x']['status']='pending';top5.write(self.p/'research.json',r)
        with self.assertRaisesRegex(ValueError,'coverage'):top5.validate(self.p)
    def test_generated_footage_is_not_gameplay(self):
        d=self.load();d['sources'][0]['content_type']='generated';self.save(d)
        with self.assertRaisesRegex(ValueError,'Fan-made'):top5.validate(self.p)
    def test_changed_source_invalidates_inspection(self):
        d=self.load();Path(d['sources'][0]['file']).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'Source file changed'):top5.validate(self.p)
    def test_a_silent_source_is_rejected(self):
        self.probe_mock.return_value={'has_audio':False}
        with self.assertRaisesRegex(ValueError,'audio'):top5.validate(self.p)
    def test_cuts_outside_inspected_window_are_rejected(self):
        d=self.load();e=Path(d['moments'][0]['inspection']);r=top5.read(e/'inspection.json');r['start']=3;top5.write(e/'inspection.json',r)
        with self.assertRaisesRegex(ValueError,'outside inspected'):top5.validate(self.p)
    def test_visual_review_requires_all_five_scenes(self):
        self.ready_fixture();r=top5.read(self.p/'test-review.json');r['scenes'].pop();top5.write(self.p/'test-review.json',r)
        with self.assertRaisesRegex(ValueError,'all five'):top5.review(self.p,self.p/'test-review.json')
    def test_caption_does_not_tag_x_accounts_on_instagram(self):
        (self.p/'project').mkdir();d=self.load();d['sources'][0]['creator']='@a-different-platform-handle';top5.captions(self.p,d)
        self.assertNotIn('@a-different',(self.p/'project/instagram-caption.txt').read_text(encoding='utf-8'))
    def test_cannot_publish_to_the_wrong_account(self):
        evidence=self.ready_fixture()
        with self.assertRaisesRegex(ValueError,'Wrong publishing account'):top5.record_publish(self.p,'instagram','https://www.instagram.com/reel/ABC/','terraledgerr',evidence,True)
    def test_uncertain_publication_cannot_be_marked_done(self):
        evidence=self.ready_fixture()
        with self.assertRaisesRegex(ValueError,'actual platform confirmation'):top5.record_publish(self.p,'youtube','https://www.youtube.com/shorts/ABC','@AAKASHTIGER',evidence,False)
    def test_partial_publication_resumes_without_duplicate_upload(self):
        evidence=self.ready_fixture();url='https://www.youtube.com/shorts/ABC'
        top5.record_publish(self.p,'youtube',url,'@AAKASHTIGER',evidence,True)
        self.assertEqual(top5.read(self.p/'state.json')['status'],'publishing')
        self.assertEqual(top5.record_publish(self.p,'youtube',url,'@AAKASHTIGER',evidence,True)['youtube']['url'],url)
        with self.assertRaisesRegex(ValueError,'Already published'):top5.record_publish(self.p,'youtube','https://www.youtube.com/shorts/DIFFERENT','@AAKASHTIGER',evidence,True)
        top5.record_publish(self.p,'instagram','https://www.instagram.com/reel/ABC/','aakashtiger10',evidence,True)
        self.assertEqual(top5.read(self.p/'state.json')['status'],'published')
    def test_editing_manifest_after_review_invalidates_publication(self):
        evidence=self.ready_fixture();d=self.load();d['moments'][0]['narration']='Number five. Changed.';self.save(d)
        with self.assertRaisesRegex(ValueError,'inputs changed'):top5.record_publish(self.p,'youtube','https://www.youtube.com/shorts/ABC','@AAKASHTIGER',evidence,True)
    def test_plan_only_research_does_not_claim_platform_coverage(self):
        top5.research(self.p,plan_only=True)
        self.assertEqual(top5.read(self.p/'research.json')['platforms']['youtube']['detail'],'TEST FIXTURE: no live research claimed.')
        self.assertIn('Search plan only',top5.read(self.p/'research-plan.json')['note'])
    def test_requested_theme_is_not_silently_ignored_on_resume(self):
        with self.assertRaisesRegex(ValueError,'unfinished episode'):top5.new('physics')
    def test_unselected_downloads_do_not_consume_future_content(self):
        d=self.load();d['sources'].append({**d['sources'][0],'id':'unused','url':'https://www.youtube.com/watch?v=unused00000'});self.save(d)
        self.assertNotIn('unused',[s['id'] for s in top5.used_rows()[0]['sources']])
        top5.archive(self.p)
        self.assertNotIn('unused',[s['id'] for s in top5.history()['episodes'][0]['sources']])
    def test_profile_url_cannot_be_saved_as_a_published_reel(self):
        evidence=self.ready_fixture()
        with self.assertRaisesRegex(ValueError,'permalink'):top5.record_publish(self.p,'instagram','https://www.instagram.com/aakashtiger10/','aakashtiger10',evidence,True)
    def test_source_identity_must_be_verified_after_download(self):
        d=self.load();d['sources'][0]['content_type']='unverified';self.save(d)
        with self.assertRaisesRegex(ValueError,'Verify whether'):top5.validate(self.p)
    def test_narration_cannot_cover_the_payoff_and_render_never_starts(self):
        def prepared(project,*args,**kwargs):
            project.mkdir();top5.write(project/'edit-plan.json',{'moments':[{'name':'Test payoff','payoff_window':[0,3],'narration_offset':0,'narration_duration':2}]})
        with patch('composition.build',side_effect=prepared),patch('editor.render') as render:
            with self.assertRaisesRegex(ValueError,'covers the original payoff'):top5.build_episode(self.p)
            render.assert_not_called()
        self.assertEqual(top5.read(self.p/'state.json')['status'],'needs_attention')
    def test_repeat_build_reuses_a_checked_unchanged_export(self):
        self.ready_fixture()
        with patch('composition.build') as build:
            self.assertEqual(top5.build_episode(self.p),self.p/'project');build.assert_not_called()
    def test_pinned_old_high_view_post_is_held(self):
        s=self.load()['sources'][0];row={**s,'title':'GTA 6 interesting detail','published_at':(datetime.now(timezone.utc)-timedelta(days=30)).isoformat()}
        r=top5.prefilter_leads([row],{})[0]
        self.assertFalse(r['fresh']);self.assertFalse(r['eligible_for_inspection'])
    def test_measured_stall_is_not_reset_by_a_new_research_pass(self):
        s=self.load()['sources'][0];row={**s,'title':'GTA 6 interesting detail'}
        earlier={**s['metrics'],'observed_at':(datetime.now(timezone.utc)-timedelta(hours=1)).isoformat()}
        top5.write(self.root/'data/top5-metrics.json',{top5.canonical(s['url']):[earlier]})
        result=top5.prefilter_leads([row],{})[0]
        self.assertEqual(result['traction']['state'],'stalled');self.assertFalse(result['eligible_for_inspection'])
    def test_source_older_than_the_primary_capture_window_is_rejected(self):
        d=self.load();d['sources'][0]['published_at']=(datetime.now(timezone.utc)-timedelta(hours=30)).isoformat();self.save(d)
        with self.assertRaisesRegex(ValueError,'primary-capture window'):top5.validate(self.p)
    def test_source_newer_than_three_hours_is_not_yet_eligible(self):
        d=self.load();d['sources'][0]['published_at']=(datetime.now(timezone.utc)-timedelta(hours=1)).isoformat();self.save(d)
        with self.assertRaisesRegex(ValueError,'primary-capture window'):top5.validate(self.p)
    def test_third_party_compilation_is_rejected(self):
        d=self.load();d['sources'][0]['metadata']={'title':'GTA 6 FUNNY MOMENTS #4'};self.save(d)
        with self.assertRaisesRegex(ValueError,'compilation'):top5.validate(self.p)
    def test_legacy_gta5_footage_is_rejected(self):
        d=self.load();d['sources'][0]['metadata']={'title':'GTA 5 funny police moment'};self.save(d)
        with self.assertRaisesRegex(ValueError,'GTA V|GTA 6'):top5.validate(self.p)
    def test_unverified_game_identity_is_rejected(self):
        d=self.load();d['sources'][0]['game_verification']={'status':'pending','evidence':''};self.save(d)
        with self.assertRaisesRegex(ValueError,'GTA 6'):top5.validate(self.p)
    def test_streamer_clip_requires_split_face_region(self):
        d=self.load();d['sources'][0]['streamer']=True;d['sources'][0].update(width=1920,height=1080);self.save(d)
        with self.assertRaisesRegex(ValueError,'facecam'):top5.validate(self.p)
    def test_streamer_clip_uses_top_bottom_split(self):
        d=self.load();d['sources'][0].update(streamer=True,width=1920,height=1080);d['moments'][0].update(face_crop=[0,460,390,240],layout='split');self.save(d)
        self.assertTrue(top5.validate(self.p)['passed'])
    def test_gameplay_only_clip_cannot_force_split(self):
        d=self.load();d['moments'][0]['layout']='split';self.save(d)
        with self.assertRaisesRegex(ValueError,'full-frame'):top5.validate(self.p)

class SharedSourcePolicy(unittest.TestCase):
    def config(self):
        return {'min_age_hours':3,'max_age_hours':24,'source_policy':{'reject_legacy_gta':True,'reject_third_party_compilations':True,'require_game_check':'gta6_only'}}
    def source(self,**extra):
        return {'id':'s1','published_at':(datetime.now(timezone.utc)-timedelta(hours=5)).isoformat(),
                'metadata':{'title':'GTA 6 stream moment'},
                'provenance':{'type':'original_gameplay','evidence':'Creator uploaded own capture.'},
                'game_verification':{'status':'verified','game':'GTA6','evidence':'Jason and Lucia visible in Leonida.'},
                'streamer':False,**extra}
    def test_creator_affiliated_highlight_is_primary_capture(self):
        s=self.source(provenance={'type':'creator_affiliated_highlight','evidence':'Linked from the creator profile.'})
        top5.check_source_policy(s,self.config())
    def test_third_party_provenance_is_rejected(self):
        s=self.source(provenance={'type':'third_party_repost','evidence':'Clip farm page.'})
        with self.assertRaisesRegex(ValueError,'provenance'):top5.check_source_policy(s,self.config())
    def test_streamer_flag_is_mandatory(self):
        s=self.source();s.pop('streamer')
        with self.assertRaisesRegex(ValueError,'streamer'):top5.check_source_policy(s,self.config())
    def test_missing_provenance_evidence_is_rejected(self):
        s=self.source(provenance={'type':'original_stream','evidence':''})
        with self.assertRaisesRegex(ValueError,'evidence'):top5.check_source_policy(s,self.config())
    def test_compilation_title_is_never_primary(self):
        self.assertTrue(top5.is_compilation('GTA 6 BEST MOMENTS #12'))
        self.assertFalse(top5.is_compilation('GTA 6 stream: police chase gone wrong'))

if __name__=='__main__':unittest.main()
