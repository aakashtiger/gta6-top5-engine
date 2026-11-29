import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import unittest
from datetime import datetime,timezone,timedelta
from traction import evaluate,metrics,content_hold
from reddit_adapter import normalize

STRICT={'gate_reach':True}

class TractionTests(unittest.TestCase):
    def setUp(self):self.now=datetime.now(timezone.utc)
    def video(self,views=None,likes=None,age=2):
        return {'platform':'youtube','published_at':(self.now-timedelta(hours=age)).isoformat(),
                'metrics':metrics(views=views,likes=likes,observed_at=self.now.isoformat())}
    def test_unknown_is_not_zero_and_still_ranks_as_unmeasured(self):
        self.assertIsNone(metrics()['views'])
        result=evaluate(self.video(),at=self.now)
        self.assertEqual(result['state'],'unmeasured')
        self.assertTrue(result['eligible'])
        self.assertIsNone(result['count'])
    def test_a_real_capture_with_one_view_is_not_disqualified(self):
        result=evaluate(self.video(1),at=self.now)
        self.assertTrue(result['eligible'])
        self.assertEqual(result['state'],'low_reach')
        self.assertEqual(result['count'],1)
    def test_high_reach_does_not_claim_measured_growth_from_one_observation(self):
        result=evaluate(self.video(50000),at=self.now)
        self.assertTrue(result['eligible'])
        self.assertEqual(result['state'],'high_reach')
        self.assertIsNone(result['growth_per_hour'])
    def test_measured_stall_is_recorded_but_never_blocks(self):
        previous=metrics(views=100000,observed_at=(self.now-timedelta(hours=1)).isoformat())
        result=evaluate(self.video(100000),[previous],at=self.now)
        self.assertTrue(result['eligible'])
        self.assertEqual(result['state'],'stalled')
    def test_once_daily_runs_can_detect_a_stalled_post(self):
        previous=metrics(views=100000,observed_at=(self.now-timedelta(hours=24)).isoformat())
        result=evaluate(self.video(100000,age=36),[previous],at=self.now)
        self.assertEqual(result['state'],'stalled')
        self.assertEqual(result['sample_minutes'],1440)
    def test_real_growth_qualifies_and_too_short_a_sample_does_not_claim_velocity(self):
        previous=metrics(views=1000,observed_at=(self.now-timedelta(hours=1)).isoformat())
        result=evaluate(self.video(2000),[previous],at=self.now)
        self.assertEqual(result['growth_per_hour'],1000)
        self.assertEqual(result['state'],'growing')
        brief=metrics(views=49000,observed_at=(self.now-timedelta(minutes=1)).isoformat())
        self.assertIsNone(evaluate(self.video(50000),[brief],at=self.now)['growth_per_hour'])
    def test_old_counters_and_counter_decreases_are_flagged_not_dropped(self):
        item=self.video(50000)
        item['metrics']['observed_at']=(self.now-timedelta(hours=8)).isoformat()
        self.assertEqual(evaluate(item,at=self.now)['state'],'needs_refresh')
        previous=metrics(views=70000,observed_at=(self.now-timedelta(hours=1)).isoformat())
        self.assertEqual(evaluate(self.video(50000),[previous],at=self.now)['state'],'counter_changed')
    def test_instagram_likes_never_become_invented_views(self):
        result=evaluate(self.video(likes=6000),at=self.now)
        self.assertTrue(result['eligible'])
        self.assertEqual(result['metric'],'likes')
    def test_reddit_scores_are_not_views_and_missing_scores_remain_unknown(self):
        source={'id':'reddit-gta6','name':'r/GTA6','subreddit':'GTA6'}
        post={'permalink':'/r/GTA6/comments/abc123/test/','created_utc':(self.now-timedelta(hours=2)).timestamp(),
              'title':'GTA 6 detail','score':None,'num_comments':None}
        item=normalize(post,source)
        self.assertIsNone(item['metrics']['score'])
        self.assertEqual(evaluate(item,at=self.now+timedelta(seconds=1))['state'],'unmeasured')
        post.update(score=800,num_comments=80)
        item=normalize(post,source)
        result=evaluate(item,at=self.now+timedelta(seconds=1))
        self.assertTrue(result['eligible'])
        self.assertEqual(result['metric'],'score')
    def test_twitch_clip_scale_is_recorded_on_its_own_profile(self):
        item={'platform':'twitch','published_at':(self.now-timedelta(hours=20)).isoformat(),
              'metrics':metrics(views=4000,observed_at=self.now.isoformat())}
        result=evaluate(item,at=self.now)
        self.assertTrue(result['eligible']);self.assertEqual(result['state'],'early_traction')
        small=evaluate({**item,'metrics':metrics(views=100,observed_at=self.now.isoformat())},at=self.now)
        self.assertTrue(small['eligible']);self.assertEqual(small['state'],'low_reach')
    def test_strict_mode_is_opt_in_and_restores_the_reach_gate(self):
        self.assertFalse(evaluate(self.video(0),rules=STRICT,at=self.now)['eligible'])
        self.assertFalse(evaluate(self.video(100),rules=STRICT,at=self.now)['eligible'])
        self.assertTrue(evaluate(self.video(5000),rules=STRICT,at=self.now)['eligible'])
        previous=metrics(views=100000,observed_at=(self.now-timedelta(hours=1)).isoformat())
        self.assertFalse(evaluate(self.video(100000),[previous],rules=STRICT,at=self.now)['eligible'])
    def test_future_date_is_still_refused(self):
        item=self.video(5000)
        item['published_at']=(self.now+timedelta(hours=2)).isoformat()
        self.assertFalse(evaluate(item,at=self.now)['eligible'])
    def test_partial_settings_keep_other_thresholds(self):
        self.assertTrue(evaluate(self.video(5000),rules={'video':{'high_reach':4000}},at=self.now)['eligible'])
    def test_legacy_compilations_are_not_passed_off_as_gta6_moments(self):
        self.assertIsNotNone(content_hold({'title':'Funniest GTA moments whilst you wait for GTA 6'}))
        self.assertIsNotNone(content_hold({'title':'Farewell GTA V'}))
        self.assertIsNone(content_hold({'title':'GTA 6 gameplay detail'}))

if __name__=='__main__':unittest.main()
