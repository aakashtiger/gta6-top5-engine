"""Regression tests for the critic, failure ledger and bounded retries.

Each case here is a real failure mode the earlier pipeline let through: a ten
second scrap sold as a standalone, a stale facecam crop, narration over the
punchline, a watermarked repost, and the same event scheduled twice.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
import critic
import failures
import storytelling


def source(**extra):
    return {'id': 's1', 'width': 1920, 'height': 1080, 'streamer': False,
            'face_camera': False, **extra}


def clip(**extra):
    return {'id': 'c1', 'title': 'Test clip', 'source': 's1', 'event_key': 'event-1',
            'start': 0, 'end': 40, 'payoff_window': [4, 8],
            'visual_observation': 'The car leaves the road and rolls.', **extra}


STANDALONE = {'duration_seconds': [30, 60],
              'selection': {'count': 1}, 'script': {'narration': False}}


class DurationGate(unittest.TestCase):
    def test_short_clip_passes_because_duration_is_a_guide(self):
        value = critic.review_clip(clip(), source(), contract=STANDALONE, total=10.1)
        self.assertTrue(value['passed'], value['failures'])
        row = next(row for row in value['checks'] if row['id'] == 'duration')
        self.assertTrue(row['advisory'])
        self.assertFalse(row['within_guide'])
        self.assertIn('guide', row['detail'])

    def test_thirty_second_event_passes_the_guide(self):
        value = critic.review_clip(clip(), source(), contract=STANDALONE, total=30.0)
        self.assertTrue(value['passed'], value['failures'])
        row = next(row for row in value['checks'] if row['id'] == 'duration')
        self.assertTrue(row['within_guide'])


class FramingGate(unittest.TestCase):
    def test_streamer_with_a_crop_too_small_for_a_face_fails(self):
        src = source(streamer=True, face_camera=True)
        value = critic.review_clip(clip(layout='split', face_crop=[0, 0, 90, 60]),
                                   src, contract=STANDALONE, total=40)
        self.assertFalse(value['passed'])
        self.assertIn('framing:Test clip', [row['id'] for row in value['failures']])

    def test_facecam_crop_outside_the_source_frame_fails(self):
        src = source(streamer=True, face_camera=True)
        value = critic.review_clip(clip(layout='split', face_crop=[1800, 900, 400, 300]),
                                   src, contract=STANDALONE, total=40)
        self.assertFalse(value['passed'])
        self.assertIn('outside the 1920x1080 source frame',
                      ' '.join(row['detail'] for row in value['failures']))

    def test_gameplay_only_cannot_force_a_split(self):
        value = critic.review_clip(clip(layout='split'), source(),
                                   contract=STANDALONE, total=40)
        self.assertFalse(value['passed'])


class ReviewGate(unittest.TestCase):
    def test_narration_covering_the_payoff_fails(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.render-temp') as temp:
            plan = {'duration': 40, 'moments': [{
                'name': 'Test clip', 'rank': 1, 'payoff_window': [4, 8],
                'narration_offset': 3.0, 'narration_duration': 6.0}]}
            (Path(temp) / 'edit-plan.json').write_text(json.dumps(plan), encoding='utf-8')
            value = critic.review_clip(clip(), source(), contract=STANDALONE,
                                       project=temp, total=40)
        self.assertFalse(value['passed'])
        self.assertTrue(any(row['id'].startswith('narration-overlap')
                            for row in value['failures']))

    def test_watermarked_repost_is_rejected(self):
        value = critic.review_clip(clip(), source(watermark=True),
                                   contract=STANDALONE, total=40)
        self.assertFalse(value['passed'])
        self.assertTrue(any(row['id'].startswith('overlay:') for row in value['failures']))

    def test_second_upload_of_the_same_event_is_rejected(self):
        episode = {'id': 'ep', 'content_type': 'top5',
                   'sources': [source(id='s1'), source(id='s2')],
                   'moments': [
                       {'rank': 5, 'name': 'A', 'source': 's1', 'event_key': 'same',
                        'start': 0, 'end': 10, 'payoff_window': [4, 8],
                        'visual_observation': 'A', 'payoff_observation': 'A changed.'},
                       {'rank': 4, 'name': 'B', 'source': 's2', 'event_key': 'same',
                        'start': 0, 'end': 10, 'payoff_window': [4, 8],
                        'visual_observation': 'B', 'payoff_observation': 'B changed.'}]}
        value = critic.review_episode(episode, contract={'selection': {'count': 2}},
                                      total=23, stage='preflight')
        self.assertFalse(value['passed'])
        self.assertTrue(any('repeated inside this edit' in row['detail']
                            for row in value['failures']))

    def test_expired_crop_is_stale_when_no_facecam_was_observed(self):
        value = critic.review_clip(clip(face_crop=[0, 100, 300, 200]), source(),
                                   contract=STANDALONE, total=40)
        self.assertFalse(value['passed'])
        self.assertTrue(any('face crop is stale' in row['detail'] for row in value['failures']))


class RetryBudget(unittest.TestCase):
    def test_clip_budget_stops_after_two_rebuilds(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.render-temp') as temp:
            state = {'retries': {'clip': 2}}
            self.assertFalse(failures.allow_retry(state, 'clip', root=temp))
            rows = failures.read(temp)
        self.assertEqual(rows[-1]['code'], 'clip-budget-exhausted')

    def test_first_retries_are_allowed(self):
        for used in (0, 1):
            self.assertTrue(failures.allow_retry({'retries': {'clip': used}}, 'clip'))

    def test_changed_inputs_restart_the_budget(self):
        spent = failures.reset_for_inputs(
            {'retries': {'export': 2}, 'retry_inputs': {'export': 'first'}},
            'export', 'second')
        self.assertEqual(failures.attempts(spent, 'export'), 0)
        self.assertTrue(failures.allow_retry(spent, 'export'))

    def test_legacy_state_uses_last_accepted_inputs(self):
        spent = failures.reset_for_inputs(
            {'retries': {'export': 2}, 'input_sha256': 'first'}, 'export', 'second')
        self.assertEqual(failures.attempts(spent, 'export'), 0)

    def test_same_inputs_keep_the_budget_spent(self):
        spent = failures.reset_for_inputs({'retries': {'export': 2}}, 'export', 'first')
        again = failures.reset_for_inputs(spent, 'export', 'first')
        self.assertEqual(failures.attempts(again, 'export'), 2)
        with tempfile.TemporaryDirectory(dir=ROOT / '.render-temp') as temp:
            self.assertFalse(failures.allow_retry(again, 'export', root=temp))


class Ledger(unittest.TestCase):
    def test_repeated_failure_is_flagged_as_recurring(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.render-temp') as temp:
            first = failures.log('build', 'duration', 'clip runs 10.1s', root=temp)
            second = failures.log('build', 'duration', 'clip runs 10.2s', root=temp)
            self.assertEqual(first['recurrence'], 1)
            self.assertEqual(second['recurrence'], 2)
            rows = failures.recurring(root=temp)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['count'], 2)
            self.assertEqual(failures.summary(temp)['total'], 2)

    def test_a_failure_needs_a_real_detail(self):
        with self.assertRaises(ValueError):
            failures.log('build', 'empty', '   ')


class ClaimProof(unittest.TestCase):
    def good(self):
        return {'rank': 1, 'name': 'Parked car',
                'narration': 'Number one: a parked car explodes when you shoot the fuel cap. '
                             'I found out the hard way, so I lost the getaway car.',
                'claim': 'A parked car explodes when you shoot the fuel cap.',
                'visual_observation': 'He fires at the car and it bursts into a fireball.',
                'payoff_observation': 'The car explodes and the player runs from the smoke.',
                'result': 'The getaway car is destroyed.'}

    def test_claim_proof_and_result_pass(self):
        value = storytelling.check_claim_proof([self.good() for _ in range(5)])
        self.assertTrue(value['passed'], value['issues'])

    def test_a_claim_without_visible_proof_fails(self):
        item = self.good()
        item.pop('visual_observation')
        item.pop('payoff_observation')
        item.pop('proof', None)
        value = storytelling.claim_proof(item)
        self.assertFalse(value['passed'])
        self.assertIn('visible proof', '; '.join(value['issues']))

    def test_script_without_a_discovery_fails(self):
        items = [self.good() for _ in range(5)]
        for item in items:
            item['narration'] = item['narration'].replace('I found out the hard way, ', '')
        value = storytelling._claim_report(items, require_discovery=True, label='test')
        self.assertFalse(value['passed'])
        self.assertTrue(any('honest discovery' in issue for issue in value['issues']))

    def test_explainer_does_not_require_personal_discovery(self):
        items = [self.good() for _ in range(5)]
        for item in items:
            item['narration'] = item['narration'].replace('I found out the hard way, ', '')
        self.assertTrue(storytelling.check_explainer(items)['passed'])


if __name__ == '__main__':
    unittest.main()
