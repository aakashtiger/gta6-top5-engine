"""The five-things listicle path: long commentary lines and a muted-source mix.

Measured rules live in top5/FIVE-THINGS-SPEC.md. These tests pin where the
listicle differs from the ranked Top 5: the line budget, the per-item fit, and
the narration-only mix that removes the source creator's voice.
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
AUDIO = json.loads((ROOT / 'house-style.json').read_text(encoding='utf-8-sig'))['audio']


def line(words):
    return ' '.join(['word'] * words)


class NarrationBudget(unittest.TestCase):
    def test_ranked_formats_keep_the_fifteen_word_line(self):
        self.assertEqual(top5_engine.narration_word_limit({'content_type': 'top5'}, SETTINGS), 15)
        self.assertEqual(top5_engine.narration_word_limit({}, SETTINGS), 15)

    def test_listicle_uses_the_long_commentary_line(self):
        self.assertEqual(top5_engine.narration_word_limit({'content_type': 'five_things'}, SETTINGS),
                         SETTINGS['listicle_narration_max_words'])

    def test_forty_word_listicle_line_is_allowed_where_top5_rejects_it(self):
        moment = {'narration': line(40)}
        self.assertEqual(top5_engine.check_narration(moment, {'content_type': 'five_things'}, SETTINGS, 14.0), 40)
        with self.assertRaisesRegex(ValueError, 'native audio only'):
            top5_engine.check_narration(moment, {'content_type': 'top5'}, SETTINGS, 14.0)

    def test_top5_item_with_no_narration_is_the_rule_now(self):
        self.assertEqual(top5_engine.check_narration({'narration': ''}, {'content_type': 'top5'}, SETTINGS, 10.0), 0)

    def test_top5_cold_open_is_the_only_narrated_segment(self):
        d = {'title': 'Crazy moments', 'moments': [
            {'rank': r, 'source': 's', 'cuts': [[0, 10]], 'payoff_window': [2, 5]}
            for r in (5, 4, 3, 2, 1)]}
        config = top5_engine.episode_opening(d)
        self.assertEqual(config['narration_mode'], 'opening_only')
        self.assertTrue(config['cold_open']['narration'])
        self.assertTrue(composition.narration_enabled(config['narration_mode'], 0))
        self.assertFalse(composition.narration_enabled(config['narration_mode'], 1))

    def test_listicle_line_must_fit_inside_its_own_clip(self):
        with self.assertRaisesRegex(ValueError, 'voice fits inside the clip'):
            top5_engine.check_narration({'narration': line(40)}, {'content_type': 'five_things'}, SETTINGS, 9.0)

    def test_empty_line_is_still_rejected(self):
        with self.assertRaisesRegex(ValueError, 'at most'):
            top5_engine.check_narration({'narration': '  '}, {'content_type': 'five_things'}, SETTINGS, 14.0)

    def test_script_words_counts_only_the_five_items(self):
        d = {'content_type': 'five_things',
             'moments': [{'narration': 'one two three'}, {'narration': 'four five'}]}
        self.assertEqual(top5_engine.listicle_script_words(d), 5)


class MixEnvelope(unittest.TestCase):
    def t(self, seconds=12.0):
        return np.linspace(0, seconds, int(seconds * 100))

    def test_listicle_mutes_the_source_under_the_narration(self):
        envelope = composition.mix_envelope(self.t(), 0.06, 10.0, listicle=True, audio_style=AUDIO)
        self.assertAlmostEqual(float(envelope.min()), 0.0)
        self.assertAlmostEqual(float(envelope.max()), 0.0)
        self.assertEqual(SETTINGS['listicle_source_audio'], 'muted')

    def test_ranked_clip_ducks_only_while_its_short_line_speaks(self):
        envelope = composition.mix_envelope(self.t(), 0.06, 4.0, audio_style=AUDIO)
        self.assertAlmostEqual(float(envelope[-1]), AUDIO['payoff_game_gain'])
        self.assertAlmostEqual(float(envelope[50]), AUDIO['intro_game_gain'])

    def test_cold_open_ducks_only_under_the_spoken_hook(self):
        envelope = composition.mix_envelope(self.t(3.0), 0.06, 2.6, is_cold=True, audio_style=AUDIO)
        self.assertAlmostEqual(float(envelope.min()), AUDIO['cold_open_game_gain_under_voice'])
        self.assertAlmostEqual(float(envelope[-1]), AUDIO['payoff_game_gain'])

    def test_unnarrated_source_only_item_stays_at_full_level(self):
        envelope = composition.mix_envelope(self.t(), 0.06, 4.0, source_only=True, audio_style=AUDIO)
        self.assertAlmostEqual(float(envelope.min()), AUDIO['payoff_game_gain'])


if __name__ == '__main__':
    unittest.main()
