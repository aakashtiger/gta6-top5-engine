"""Game registry and category-aware episode creation.

The validator used to treat GTA 6 as the system rather than one game. These
tests pin the two halves of the fix: a game can be named and verified without
hardcoding, and a non-gaming category never inherits GTA's source rules.
"""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
import games
import formats
import top5_engine

CONFIG = {
    'source_policy': {},
    'min_age_hours': 3,
    'max_age_hours': 24,
    'review_grace_hours': 48,
}


def source(**over):
    value = {
        'id': 's1',
        'published_at': (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat(),
        'metadata': {'title': 'GTA 6 crazy moment', 'description': ''},
        'provenance': {'type': 'original_stream', 'evidence': 'observed uploader is the streamer'},
        'game_verification': {'status': 'verified', 'game': 'GTA6',
                              'evidence': 'the minimap and HUD match GTA 6'},
        'streamer': True,
    }
    value.update(over)
    return value


class GameRegistry(unittest.TestCase):
    def test_aliases_resolve_to_one_id(self):
        self.assertEqual(games.canonical('gta 6'), 'GTA6')
        self.assertEqual(games.canonical('GTA VI'), 'GTA6')
        self.assertEqual(games.canonical('Grand Theft Auto VI'), 'GTA6')
        self.assertEqual(games.canonical('rdr2'), 'RDR2')

    def test_a_different_title_does_not_verify(self):
        self.assertTrue(games.accepts('GTA6', 'GTA VI'))
        self.assertFalse(games.accepts('GTA6', 'GTA V'))
        self.assertFalse(games.accepts('GTA6', 'Minecraft'))

    def test_unknown_game_lists_real_choices(self):
        with self.assertRaises(ValueError) as caught:
            games.get('halo')
        self.assertIn('GTA6', str(caught.exception))

    def test_each_game_has_a_legacy_pattern_or_none(self):
        self.assertIsNotNone(games.legacy_pattern('GTA6'))
        self.assertIsNone(games.legacy_pattern('Minecraft'))


class SourcePolicy(unittest.TestCase):
    def test_a_verified_gta6_source_passes(self):
        top5_engine.check_source_policy(source(), CONFIG, game='GTA6')

    def test_an_older_gta_title_is_refused(self):
        bad = source(metadata={'title': 'GTA V crazy moment', 'description': ''})
        with self.assertRaisesRegex(ValueError, 'older or different title'):
            top5_engine.check_source_policy(bad, CONFIG, game='GTA6')

    def test_a_verification_for_another_game_is_refused(self):
        bad = source(game_verification={'status': 'verified', 'game': 'GTA V',
                                        'evidence': 'looks like the old map'})
        with self.assertRaisesRegex(ValueError, 'Verify actual'):
            top5_engine.check_source_policy(bad, CONFIG, game='GTA6')

    def test_a_non_gaming_source_is_not_judged_against_a_game(self):
        product = source(metadata={'title': 'veggie chopper demo', 'description': ''},
                         game_verification={'status': 'unverified', 'game': '',
                                            'evidence': ''},
                         streamer=False)
        top5_engine.check_source_policy(product, CONFIG, game=None)


class CategoryThemes(unittest.TestCase):
    def test_a_category_topic_becomes_the_theme(self):
        theme = top5_engine.category_theme('kitchen', 'gadget-tests')
        self.assertEqual(theme['id'], 'gadget-tests')
        self.assertTrue(theme['test'])

    def test_an_unknown_topic_is_refused(self):
        with self.assertRaises(ValueError):
            top5_engine.category_theme('kitchen', 'not-a-topic')

    def test_random_rotation_picks_a_real_topic(self):
        theme = top5_engine.category_theme('fitness')
        self.assertNotEqual(theme['id'], 'random')
        self.assertIn(theme['id'],
                      {row['id'] for row in formats.topics('fitness')})

    def test_each_active_category_has_at_least_one_active_format(self):
        for row in formats.categories():
            if row['state'] == 'active':
                self.assertTrue(row['active_formats'], row['id'])


if __name__ == '__main__':
    unittest.main()
