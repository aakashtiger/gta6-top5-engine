"""The five-things story gate: micro-story beats, not feature announcements.

Rules and rationale: top5/STORYTELLING.md. These tests pin the shape the
validator enforces so a flat script fails review instead of shipping.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
import storytelling


GOOD = ("Number four, you can drive heavy machinery. I didn't know what this "
        "thing is called, and I wasn't even sure you could use it. But I found "
        "out that you could drive it, and I ended up flipping over one of the "
        "work trucks and smashing it to bits.")

FLAT = ("Number two is the graphics. They look really good and the lighting "
        "is realistic.")

AND_THEN = ("Number three, I drove to the store and then I robbed it and then "
            "I escaped.")


def item(rank, text, name='thing'):
    return {'rank': rank, 'name': name, 'narration': text}


class ItemBeats(unittest.TestCase):
    def test_reference_shaped_item_passes(self):
        report = storytelling.analyse(GOOD)
        self.assertTrue(report['passed'], report['issues'])
        self.assertEqual(report['score'], 100)
        self.assertTrue(report['flags']['discovery'])

    def test_feature_announcement_fails(self):
        report = storytelling.analyse(FLAT)
        self.assertFalse(report['passed'])
        self.assertFalse(report['flags']['turn'])
        self.assertFalse(report['flags']['outcome'])
        self.assertIn('no turn', ' '.join(report['issues']))

    def test_and_then_chain_is_not_a_turn(self):
        report = storytelling.analyse(AND_THEN)
        self.assertFalse(report['passed'])
        self.assertFalse(report['flags']['turn'])
        self.assertTrue(any("'and then'" in issue for issue in report['issues']))

    def test_a_consequence_without_a_turn_fails(self):
        report = storytelling.analyse(
            'Number five, I got the money and I got away.')
        self.assertTrue(report['flags']['outcome'])
        self.assertFalse(report['flags']['turn'])
        self.assertFalse(report['passed'])

    def test_second_person_counts_as_personal_voice(self):
        report = storytelling.analyse(
            'Number one, if your car flips, you can push it back over, so you '
            'do not lose the car during a chase.')
        self.assertTrue(report['flags']['personal'])
        self.assertTrue(report['passed'], report['issues'])


class PeakGate(unittest.TestCase):
    def test_rank_one_must_hold_the_highest_score(self):
        self.assertTrue(storytelling.check_peak({1: 25, 2: 24, 3: 23, 4: 23, 5: 22}))

    def test_stronger_second_item_fails_the_countdown_promise(self):
        with self.assertRaisesRegex(ValueError, 'Rank 1 must be the strongest'):
            storytelling.check_peak({1: 22, 2: 25, 3: 23, 4: 23, 5: 22})

    def test_string_keys_from_json_are_accepted(self):
        self.assertTrue(storytelling.check_peak({'1': '25', '2': '24'}))

    def test_empty_scores_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'editorial scores'):
            storytelling.check_peak({})


class ScriptGate(unittest.TestCase):
    def script(self, text, discovery=False):
        return [item(rank, text if not discovery or rank != 1 else text + ' For me it works every time.')
                for rank in (1, 2, 3, 4, 5)]

    def test_five_passing_items_with_one_discovery_pass(self):
        text = ('Number five, I shot the gate button and it opened, so the cops '
                'never saw me get inside the store.')
        report = storytelling.audit(self.script(text, discovery=True))
        self.assertTrue(report['passed'], report['issues'])
        self.assertEqual(report['discoveries'], 1)

    def test_script_without_a_discovery_fails(self):
        text = ('Number five, I shot the gate button and it opened, so the cops '
                'never saw me get inside the store.')
        report = storytelling.audit(self.script(text))
        self.assertFalse(report['passed'])
        self.assertTrue(any('honest discovery' in issue for issue in report['issues']))

    def test_audit_collects_every_failing_rank(self):
        moments = [item(r, FLAT) for r in (1, 2, 3, 4, 5)]
        report = storytelling.audit(moments)
        self.assertFalse(report['passed'])
        for rank in (1, 2, 3, 4, 5):
            self.assertTrue(any(issue.startswith(f'rank {rank}:') for issue in report['issues']))

    def test_check_script_raises_with_the_rank_and_reason(self):
        with self.assertRaisesRegex(ValueError, r'rank 2: .*no turn'):
            storytelling.check_script([item(1, GOOD), item(2, FLAT)])

    def test_empty_script_is_not_a_pass(self):
        self.assertFalse(storytelling.audit([])['passed'])


class LintGate(unittest.TestCase):
    LONG = ('Number one this product chops a whole onion into even cubes in one '
            'press and the pieces fall through the grid into the drawer below.')

    def test_and_then_fails_even_without_a_sentence_cap(self):
        report = storytelling.lint_script([item(1, AND_THEN)])
        self.assertFalse(report['passed'])
        self.assertTrue(any("'and then'" in issue for issue in report['issues']))

    def test_a_long_sentence_passes_when_the_format_sets_no_cap(self):
        report = storytelling.lint_script([item(1, self.LONG)])
        self.assertTrue(report['passed'], report['issues'])
        self.assertEqual(report['items'][0]['long_sentences'], 0)

    def test_a_long_sentence_fails_when_the_format_opts_in(self):
        report = storytelling.lint_script([item(1, self.LONG)], max_words=18)
        self.assertFalse(report['passed'])
        self.assertTrue(any('keep it to 18' in issue for issue in report['issues']))

    def test_require_lint_raises_with_the_rank(self):
        with self.assertRaisesRegex(ValueError, 'rank 1'):
            storytelling.require_lint([item(1, AND_THEN)])


if __name__ == '__main__':
    unittest.main()
