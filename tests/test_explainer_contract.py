"""Explainer rules: one session, one chain, narrated end to end.

The rejected explainer stitched three creators, repeated 3.5 s of footage, said
"one, two, three" and shipped the streamer's voice. These tests pin the rules
that make that shape impossible.
"""
import json
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
import composition
import top5_engine

SETTINGS = json.loads((ROOT / 'top5' / 'settings.json').read_text(encoding='utf-8-sig'))
CONTRACT = json.loads((ROOT / 'formats' / 'gaming-explainer.json').read_text(encoding='utf-8-sig'))


def chain(source='s1', starts=None, gaps=0.4, narration='word ' * 40):
    starts = starts or [10.0, 20.0, 30.0, 40.0, 50.0]
    moments = []
    for index, start in enumerate(starts):
        begin = start if index == 0 else starts[index - 1] + 10.0 + gaps
        moments.append({'rank': index + 1, 'name': 'beat ' + str(index + 1),
                        'source': source, 'cuts': [[begin, begin + 10.0]],
                        'narration': narration})
    return moments


class ContractTest(unittest.TestCase):
    def test_one_session_one_chain_and_no_numbers(self):
        self.assertTrue(CONTRACT['selection']['single_source'])
        self.assertTrue(CONTRACT['selection']['chronological'])
        self.assertFalse(CONTRACT['explainer']['numbered_steps'])
        self.assertEqual(CONTRACT['explainer']['source_audio'], 'muted')

    def test_review_requires_frames_audio_and_transcript(self):
        review = CONTRACT['review']
        self.assertTrue(review['frames'])
        self.assertTrue(review['audio'])
        self.assertTrue(review['transcript'])
        self.assertIn('transcript_review', CONTRACT['gates'])

    def test_script_is_wall_to_wall(self):
        self.assertEqual(CONTRACT['script']['narration_scope'], 'wall_to_wall')


class ChainTest(unittest.TestCase):
    def test_contiguous_single_source_chain_passes(self):
        d = {'content_type': 'explainer', 'moments': chain()}
        top5_engine.check_explainer_chain(d, SETTINGS, CONTRACT)

    def test_three_creators_are_refused(self):
        moments = chain()
        moments[2]['source'] = 's2'
        with self.assertRaisesRegex(ValueError, 'one session'):
            top5_engine.check_explainer_chain({'moments': moments}, SETTINGS, CONTRACT)

    def test_overlapping_footage_is_refused(self):
        moments = chain()
        moments[2]['cuts'] = [[24.0, 34.0]]
        with self.assertRaisesRegex(ValueError, 'without repeating'):
            top5_engine.check_explainer_chain({'moments': moments}, SETTINGS, CONTRACT)

    def test_a_long_jump_breaks_the_chain(self):
        with self.assertRaisesRegex(ValueError, 'within 2.0s'):
            top5_engine.check_explainer_chain(
                {'moments': chain(gaps=4.0)}, SETTINGS, CONTRACT)

    def test_numbered_steps_are_refused(self):
        moments = chain()
        moments[0]['narration'] = 'One: grab the bag.'
        with self.assertRaisesRegex(ValueError, 'not count steps'):
            top5_engine.check_explainer_chain({'moments': moments}, SETTINGS, CONTRACT)

    def test_a_short_beat_is_a_note_not_a_failure(self):
        # The whole passage is the content; a 5 s beat inside an unbroken chain
        # is kept and recorded instead of being rejected on the stopwatch.
        spans = [(10.0, 5.0), (15.2, 10.0), (25.4, 10.0), (35.6, 10.0), (45.8, 12.0)]
        moments = [{'rank': index + 1, 'name': 'beat ' + str(index + 1), 'source': 's1',
                    'cuts': [[start, start + length]], 'narration': 'word ' * 20}
                   for index, (start, length) in enumerate(spans)]
        notes = top5_engine.check_explainer_chain({'moments': moments}, SETTINGS, CONTRACT)
        self.assertTrue(any('beat guide' in note and 'beat 1' in note for note in notes))


class OpeningTest(unittest.TestCase):
    def test_no_replayed_cold_open(self):
        d = {'content_type': 'explainer', 'title': 'The GTA 6 stash loop',
             'explainer': {'opening_line': 'Here is how GTA 6 money works, start to finish.'},
             'moments': chain()}
        config = top5_engine.explainer_opening(d)
        self.assertNotIn('cold_open', config)
        self.assertEqual(config['format'], 'explainer')
        self.assertEqual(config['source_audio'], 'muted')
        self.assertTrue(config['opening_narration'])

    def test_creator_voice_is_muted_not_ducked(self):
        t = np.linspace(0, 10, 1000)
        envelope = composition.mix_envelope(t, 0.06, 8.0, muted=True,
                                            audio_style={'payoff_game_gain': .95})
        self.assertEqual(float(envelope.max()), 0.0)


class NarrationBudgetTest(unittest.TestCase):
    def setUp(self):
        self.episode = {'content_type': 'explainer',
                        'explainer': {'opening_line': 'Four stash vans.'}}

    def test_currency_is_counted_as_spoken_words(self):
        # The voice says "$106,800" as seven words, so a typed count of one
        # would let a beat overflow its footage.
        self.assertEqual(top5_engine.spoken_count('$106,800'), 7)
        self.assertEqual(top5_engine.spoken_count('100k'), 3)
        self.assertEqual(top5_engine.spoken_count('teddy-bear'), 2)

    def test_a_number_heavy_beat_fits_its_footage(self):
        moment = {'rank': 4, 'narration':
                  'Then a bag breaks its cap and the corner jumps to $106,800.'}
        self.assertEqual(
            top5_engine.check_narration(moment, self.episode, SETTINGS, 6.0), 18)

    def test_a_line_that_would_overflow_is_refused(self):
        moment = {'rank': 3, 'narration': 'word ' * 30}
        with self.assertRaisesRegex(ValueError, 'spoken words'):
            top5_engine.check_narration(moment, self.episode, SETTINGS, 6.0)

    def test_a_line_too_short_to_fill_the_beat_is_refused(self):
        moment = {'rank': 3, 'narration': 'Short line here.'}
        with self.assertRaisesRegex(ValueError, 'at least 13 spoken words'):
            top5_engine.check_narration(moment, self.episode, SETTINGS, 6.0)


class CoverageTest(unittest.TestCase):
    def test_words_in_order_count_and_gaps_do_not(self):
        script = 'the stash bag pays you before the van moves'
        self.assertGreaterEqual(top5_engine.script_coverage(script, script), 0.99)
        self.assertLess(top5_engine.script_coverage(script, 'completely different words'), 0.2)

    def test_empty_script_never_passes(self):
        self.assertEqual(top5_engine.script_coverage('', 'anything'), 0.0)


if __name__ == '__main__':
    unittest.main()
