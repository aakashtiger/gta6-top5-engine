"""The format registry: categories, contracts and applicability.

These tests pin the expansion contract. A new category is data; a format states
its discovery, script, framing, payoff and gates; a silent format must not be
failed for a script it never had.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
import formats


class CategoryTest(unittest.TestCase):
    def test_gaming_kitchen_baby_sports_fitness_and_garden_are_active(self):
        rows = {row['id']: row for row in formats.categories()}
        for name in ('gaming', 'kitchen', 'baby', 'sports', 'fitness', 'garden'):
            self.assertTrue(rows[name]['available'], name)
            self.assertEqual(rows[name]['state'], 'active')
        self.assertFalse(rows['news']['available'])
        self.assertEqual(rows['news']['state'], 'planned')

    def test_gaming_owns_four_active_formats(self):
        rows = {row['id']: row for row in formats.categories()}
        self.assertEqual(set(rows['gaming']['active_formats']),
                         {'gaming-top5', 'gaming-listicle', 'gaming-standalone',
                          'gaming-explainer'})

    def test_topics_are_owned_by_the_category(self):
        kitchen = [row['id'] for row in formats.topics('kitchen')]
        self.assertIn('kitchen-finds', kitchen)
        self.assertEqual(kitchen[-1], 'random')
        garden = [row['id'] for row in formats.topics('garden')]
        self.assertEqual(garden[-1], 'random')
        baby = [row['id'] for row in formats.topics('baby')]
        self.assertIn('baby-gear', baby)

    def test_unknown_category_is_refused(self):
        with self.assertRaises(ValueError):
            formats.category_for('podcasts')

    def test_tree_lists_active_and_planned_formats_per_category(self):
        tree = {row['id']: row for row in formats.tree()}
        self.assertTrue(tree['kitchen']['available'])
        self.assertIn('kitchen-finds',
                      {row['id'] for row in tree['kitchen']['formats']})
        planned = {row['id']: row for row in tree['news']['formats']}
        self.assertEqual(planned['news-update']['status'], 'planned')
        self.assertTrue(planned['news-update']['blocked_reason'])

    def test_choose_resolves_one_format_or_names_the_choices(self):
        self.assertEqual(formats.choose('fitness')['id'], 'fitness-five-things')
        with self.assertRaisesRegex(ValueError, 'Choose a format'):
            formats.choose('gaming')


class FormatTest(unittest.TestCase):
    def test_every_format_has_a_contract(self):
        for row in formats.formats():
            contract = formats.contract(row['id'])
            self.assertEqual(contract['id'], row['id'])
            self.assertEqual(contract['category'], row['category'])
            self.assertTrue(contract['payoff']['definition'])
            self.assertTrue(contract['gates'])
            self.assertIn('applicability', contract)

    def test_aliases_resolve_to_registry_ids(self):
        self.assertEqual(formats.get('top5')['id'], 'gaming-top5')
        self.assertEqual(formats.get('listicle')['id'], 'gaming-listicle')
        self.assertEqual(formats.get('five-things')['id'], 'gaming-listicle')
        self.assertEqual(formats.get('standalone')['id'], 'gaming-standalone')

    def test_planned_formats_state_why_they_are_blocked(self):
        for name in ('kitchen-how-to', 'news-update'):
            row = formats.get(name)
            self.assertEqual(row['status'], 'planned')
            self.assertTrue(row['blocked_reason'])

    def test_archetypes_supply_the_shape_and_packs_override(self):
        self.assertIn('five-lessons', formats.archetypes())
        kitchen = formats.get('kitchen-finds')
        self.assertEqual(kitchen['archetype'], 'five-products')
        self.assertTrue(kitchen['selection']['product']['required'])
        self.assertEqual(kitchen['script']['kind'], 'continuous_roundup')
        baby = formats.get('baby-five-things')
        self.assertEqual(baby['archetype'], 'five-lessons')
        self.assertTrue(baby['selection']['lesson']['required'])
        self.assertEqual(baby['adapter'], 'product')
        # Sentence length is per-format: lessons opt in, product demos do not.
        self.assertEqual(baby['script']['max_sentence_words'], 18)
        self.assertIsNone(kitchen['script'].get('max_sentence_words'))

    def test_unknown_format_lists_real_choices(self):
        with self.assertRaises(ValueError) as caught:
            formats.get('podcast')
        self.assertIn('gaming-top5', str(caught.exception))

    def test_standalone_is_optional_narration_and_requires_a_visible_response(self):
        contract = formats.contract('gaming-standalone')
        self.assertFalse(contract['applicability']['narration'])
        self.assertIn('visible_response', contract['gates'])
        self.assertEqual(contract['duration_seconds'], [30, 60])

    def test_explainer_is_active_and_uses_the_continuous_engine(self):
        contract = formats.contract('gaming-explainer')
        self.assertTrue(contract['applicability']['narration'])
        self.assertEqual(contract['engine'], 'listicle')
        self.assertEqual(contract['content_type'], 'explainer')
        self.assertEqual(contract['script']['story_gate'], 'explainer_story')

    def test_listicle_gate_is_claim_proof_result(self):
        contract = formats.contract('gaming-listicle')
        self.assertIn('claim_proof_result', contract['gates'])
        self.assertEqual(contract['script']['story_gate'], 'claim_proof_result')

    def test_listicle_requires_lessons_sync_complete_cuts_and_no_facecam(self):
        contract = formats.contract('gaming-listicle')
        for gate in ('lesson_gate', 'narration_action_sync', 'listicle_cut_complete',
                     'no_streamer_face', 'sync_review'):
            self.assertIn(gate, contract['gates'])
        self.assertTrue(contract['selection']['lesson']['required'])
        self.assertTrue(contract['selection']['sync']['required'])
        self.assertTrue(contract['selection']['cut']['single'])
        self.assertEqual(contract['selection']['framing']['mode'], 'full')
        self.assertEqual(contract['selection']['framing']['facecam'], 'never')
        self.assertEqual(contract['selection']['audio']['source_audio'], 'muted')
        self.assertEqual(contract['script']['lesson_gate'], 'lesson')
        self.assertEqual(contract['script']['sync_gate'], 'narration_action_sync')

    def test_narrated_format_keeps_text_gates(self):
        applicability = formats.contract('gaming-top5')['applicability']
        self.assertTrue(applicability['narration'])
        self.assertTrue(applicability['story'])
        self.assertTrue(applicability['pacing'])
        self.assertEqual(applicability['not_applicable'], [])

    def test_silent_format_marks_text_checks_not_applicable(self):
        fake = {'gates': ['source_policy', 'narration', 'story_peak', 'pacing', 'hook',
                          'payoff_audit'],
                'script': {'narration': False},
                'packaging': {}}
        applicability = formats.applicability(fake)
        self.assertFalse(applicability['narration'])
        self.assertFalse(applicability['pacing'])
        self.assertFalse(applicability['hook'])
        self.assertEqual(set(applicability['required_gates']),
                         {'source_policy', 'payoff_audit'})
        for name in ('narration', 'story', 'pacing', 'hook'):
            self.assertIn(name, applicability['not_applicable'])

    def test_legacy_episode_resolves_by_content_type(self):
        self.assertEqual(formats.contract_for_episode({'content_type': 'top5'})['id'],
                         'gaming-top5')
        self.assertEqual(formats.contract_for_episode({'content_type': 'five_things'})['id'],
                         'gaming-listicle')
        self.assertEqual(formats.contract_for_episode({'content_type': 'single_best'})['id'],
                         'gaming-standalone')

    def test_explicit_episode_format_wins(self):
        contract = formats.contract_for_episode({'content_type': 'top5',
                                                 'format': 'gaming-standalone'})
        self.assertEqual(contract['id'], 'gaming-standalone')

    def test_unknown_content_type_has_no_contract(self):
        self.assertIsNone(formats.contract_for_episode({'content_type': 'podcast'}))
        self.assertIsNone(formats.contract_for_episode({}))

    def test_summary_lines_cover_every_category(self):
        text = '\n'.join(formats.summary_lines())
        for label in ('Video games', 'Kitchen finds', 'Baby & parenting',
                      'News & updates', 'Garden hacks'):
            self.assertIn(label, text)


if __name__ == '__main__':
    unittest.main()
