"""Runtime is a guide; the content gates are the hard ones.

The user's rule: a video may land a little long or a little short as long as
every required beat is actually in it. These tests pin that split — a take
outside its guide is kept and recorded, while the rules that make the beat
watchable (one cut, a beat before the onset, a settle after it) still fail.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
import top5_engine

CONTRACT = {'selection': {'cut': {}}}


def moment(length=26.0, cuts=None):
    return {'rank': 1, 'name': 'one', 'start': 0.0, 'end': length,
            'cuts': cuts or [[0.0, length]]}


REPORT = {'onset': 1.0, 'consequence': 18.0}


class RankedCutGuide(unittest.TestCase):
    def test_a_long_take_is_kept_with_a_note(self):
        note = top5_engine.check_ranked_cut(moment(26.0), 26.0, REPORT, CONTRACT)
        self.assertIn('item guide', note)
        self.assertIn('26.0s', note)

    def test_a_take_inside_the_guide_has_nothing_to_report(self):
        self.assertIsNone(top5_engine.check_ranked_cut(moment(12.0), 12.0,
                                                       {'onset': 1.0, 'consequence': 8.0},
                                                       CONTRACT))

    def test_two_cuts_are_still_refused(self):
        with self.assertRaisesRegex(ValueError, 'one continuous cut'):
            top5_engine.check_ranked_cut(moment(10.0, [[0.0, 4.0], [5.0, 10.0]]),
                                         10.0, REPORT, CONTRACT)

    def test_the_onset_still_needs_a_lead(self):
        with self.assertRaisesRegex(ValueError, 'before the onset'):
            top5_engine.check_ranked_cut(moment(12.0), 12.0,
                                         {'onset': 0.2, 'consequence': 8.0}, CONTRACT)

    def test_the_consequence_still_needs_a_settle(self):
        with self.assertRaisesRegex(ValueError, 'after the consequence'):
            top5_engine.check_ranked_cut(moment(12.0), 12.0,
                                         {'onset': 1.0, 'consequence': 11.6}, CONTRACT)


if __name__ == '__main__':
    unittest.main()
