"""The corrected five-things contract: lesson, framing, complete cut, sync, review.

The published listicle that prompted this repair showed a streamer facecam,
carried the streamer's voice, opened mid-action and taught nothing. These tests
pin the gates that make each of those failures impossible.
"""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
import storytelling
import top5_engine

CONTRACT = json.loads((ROOT / 'formats' / 'gaming-listicle.json')
                      .read_text(encoding='utf-8-sig'))


def item(rank=1, **over):
    value = {
        'rank': rank,
        'name': f'item {rank}',
        'source': 's1',
        'cuts': [[0.0, 4.5]],
        'payoff_window': [1.5, 4.0],
        'narration': ('Number five: you can eat at the diner to fill the fat bar, '
                      'then work out to burn it off.'),
        'lesson': {
            'kind': 'mechanic',
            'learned': 'you can eat at the diner to fill the fat bar',
            'how': 'eat at the diner then work out',
            'result': 'the fat bar fills then burns off',
        },
        'context': {
            'starts_at': 0.0,
            'problem': 'the player is hungry and the fat bar is empty',
            'onset': 2.2,
            'consequence': 3.2,
            'ends_at': 4.5,
            'observation': 'frame zero shows the diner counter and an empty fat bar',
        },
        'sync': {'action': {'phrase': 'eat at the diner', 'at': 2.2},
                 'result': {'phrase': 'burn it off', 'at': 3.5}},
    }
    value.update(over)
    return value


REPORT = {'onset': 2.2, 'action': 2.2, 'consequence': 3.2}


class LessonGate(unittest.TestCase):
    def test_a_transferable_lesson_passes(self):
        report = storytelling.check_lesson([item(r) for r in range(1, 6)])
        self.assertTrue(report['passed'])
        self.assertTrue(all(row['flags']['transferable'] for row in report['items']))

    def test_a_moment_with_no_lesson_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'lesson'):
            storytelling.check_lesson([item(r, lesson={}) for r in range(1, 6)])

    def test_a_one_off_moment_with_no_transferable_method_is_rejected(self):
        weak = item(1, lesson={'kind': 'mechanic', 'learned': 'the bike stepped out',
                               'how': 'he rode slowly past the kerb',
                               'result': 'the bike wobbled'},
                    narration='Number five: the bike stepped out and wobbled.')
        with self.assertRaisesRegex(ValueError, 'transferable'):
            storytelling.check_lesson([weak])

    def test_an_unknown_lesson_kind_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'kind'):
            storytelling.check_lesson([item(1, lesson={**item()['lesson'],
                                                       'kind': 'vibes'})])


class FramingGate(unittest.TestCase):
    source = {'id': 's1', 'width': 1920, 'height': 1080, 'face_camera': True,
              'face_crop': [1500, 20, 300, 300], 'streamer': True}

    def test_a_crop_off_the_facecam_is_full_frame(self):
        moment = item(crop=[0, 0, 1400, 1080])
        self.assertEqual(top5_engine.framing_policy(moment, self.source, 'five_things'),
                         'full')

    def test_a_crop_that_still_contains_the_facecam_is_refused(self):
        moment = item(crop=[1300, 0, 600, 1080])
        with self.assertRaisesRegex(ValueError, 'contains the streamer facecam'):
            top5_engine.framing_policy(moment, self.source, 'five_things')

    def test_a_facecam_split_is_refused(self):
        moment = item(face_crop=[1500, 20, 300, 300])
        with self.assertRaisesRegex(ValueError, 'never shows a streamer facecam'):
            top5_engine.framing_policy(moment, self.source, 'five_things')

    def test_a_facecam_source_with_no_crop_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'crop it out'):
            top5_engine.framing_policy(item(), self.source, 'five_things')

    def test_the_hook_never_inherits_the_facecam(self):
        d = {'title': '5 things', 'content_type': 'five_things',
             'listicle': {'opening_line': 'In GTA 6, five things, no spoilers.'},
             'moments': [item(r, face_crop=[1500, 20, 300, 300],
                              crop=[0, 0, 1400, 1080]) for r in range(1, 6)]}
        config = top5_engine.listicle_opening(d)
        self.assertEqual(config['source_audio'], 'muted')
        self.assertNotIn('face_crop', config['cold_open'])
        self.assertNotIn('layout', config['cold_open'])


class CutGate(unittest.TestCase):
    def test_a_complete_take_passes(self):
        row = top5_engine.check_listicle_cut(item(), 4.5, REPORT, CONTRACT)
        self.assertTrue(row['passed'])
        self.assertGreaterEqual(row['lead'], 0.6)
        self.assertGreaterEqual(row['tail'], 0.8)

    def test_opening_mid_action_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'lead-in'):
            top5_engine.check_listicle_cut(item(), 4.5,
                                           {**REPORT, 'onset': 0.2}, CONTRACT)

    def test_cutting_on_the_hit_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'result lands'):
            top5_engine.check_listicle_cut(item(), 4.5,
                                           {**REPORT, 'consequence': 4.2}, CONTRACT)

    def test_a_stitched_item_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'one continuous cut'):
            top5_engine.check_listicle_cut(item(cuts=[[0, 2], [2.2, 4]]), 4.5,
                                           REPORT, CONTRACT)


class SyncGate(unittest.TestCase):
    def test_action_and_result_lines_timed_to_the_frames_pass(self):
        row = top5_engine.check_narration_action_sync(item(), 4.5, REPORT, CONTRACT)
        self.assertTrue(row['passed'])
        self.assertEqual(row['action_at'], 2.2)
        self.assertEqual(row['result_at'], 3.5)

    def test_action_words_after_the_action_are_refused(self):
        late = item(cuts=[[0.0, 4.5]], payoff_window=[0.5, 4.0],
                    sync={'action': {'phrase': 'eat at the diner', 'at': 3.5},
                          'result': {'phrase': 'burn it off', 'at': 4.0}})
        with self.assertRaisesRegex(ValueError, 'say it while it happens'):
            top5_engine.check_narration_action_sync(late, 4.5, REPORT, CONTRACT)

    def test_result_words_before_the_consequence_are_refused(self):
        early = item(sync={'action': {'phrase': 'eat at the diner', 'at': 2.0},
                           'result': {'phrase': 'burn it off', 'at': 2.5}})
        with self.assertRaisesRegex(ValueError, 'after it lands'):
            top5_engine.check_narration_action_sync(early, 4.5, REPORT, CONTRACT)

    def test_a_phrase_that_is_not_spoken_is_refused(self):
        missing = item(sync={'action': {'phrase': 'order the big breakfast', 'at': 2.0},
                             'result': {'phrase': 'burn it off', 'at': 3.4}})
        with self.assertRaisesRegex(ValueError, 'not in the narration'):
            top5_engine.check_narration_action_sync(missing, 4.5, REPORT, CONTRACT)

    def test_a_missing_sync_block_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'Declare item.sync'):
            top5_engine.check_narration_action_sync(item(sync=None), 4.5, REPORT,
                                                    CONTRACT)


class ReviewGate(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / '.render-temp')
        self.p = Path(self.temp.name)
        (self.p / 'project').mkdir()
        self.export = self.p / 'project' / 'short.mp4'
        self.export.write_bytes(b'finished listicle')
        self.sha = hashlib.sha256(self.export.read_bytes()).hexdigest()
        (self.p / 'episode.json').write_text(json.dumps({
            'content_type': 'five_things',
            'moments': [item(r) for r in range(1, 6)],
        }), encoding='utf-8')
        (self.p / 'project' / 'finished-transcript.json').write_text(json.dumps({
            'export_sha256': self.sha, 'coverage': 0.95,
        }), encoding='utf-8')
        self.review = {
            'export_sha256': self.sha, 'passed': True, 'listened': True,
            'creator_voice_audible': False,
            'items': [{'rank': r, 'at': 2.0, 'heard': 'eat at the diner',
                       'visible': 'the player eats at the counter',
                       'narration_follows_action': True} for r in range(1, 6)],
        }
        self.write_review()

    def tearDown(self):
        self.temp.cleanup()

    def write_review(self, **over):
        value = {**self.review, **over}
        (self.p / 'project' / 'sync-review.json').write_text(
            json.dumps(value), encoding='utf-8')

    def test_a_complete_sync_review_passes(self):
        top5_engine.require_listicle_review(self.p, self.sha)

    def test_a_review_with_the_creator_voice_fails(self):
        self.write_review(creator_voice_audible=True)
        with self.assertRaisesRegex(ValueError, 'creator voice'):
            top5_engine.require_listicle_review(self.p, self.sha)

    def test_a_review_for_a_different_export_fails(self):
        self.write_review(export_sha256='0' * 64)
        with self.assertRaisesRegex(ValueError, 'not for this exact export'):
            top5_engine.require_listicle_review(self.p, self.sha)

    def test_a_partial_review_fails(self):
        self.write_review(items=self.review['items'][:4])
        with self.assertRaisesRegex(ValueError, 'all five items'):
            top5_engine.require_listicle_review(self.p, self.sha)

    def test_a_review_that_does_not_follow_the_action_fails(self):
        items = [dict(row) for row in self.review['items']]
        items[0]['narration_follows_action'] = False
        self.write_review(items=items)
        with self.assertRaisesRegex(ValueError, 'follows the action'):
            top5_engine.require_listicle_review(self.p, self.sha)


if __name__ == '__main__':
    unittest.main()
