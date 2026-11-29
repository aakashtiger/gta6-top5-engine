"""The teachable-item gate: a lesson needs a situation, a method and a context.

The five-things listicle shipped four items the user could not use: a beach
brawl, a timed range and a deadlift were described, not taught, and two clips
opened after the setup had already happened. These tests pin the editorial
questions that make that impossible: when does the viewer need this, what do
they do, what would they wrongly do instead, and does the cut actually show the
situation before the action?
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
import lesson

CONTRACT = json.loads((ROOT / 'formats' / 'gaming-listicle.json')
                      .read_text(encoding='utf-8-sig'))


def item(rank=1, **over):
    value = {
        'rank': rank,
        'name': f'item {rank}',
        'narration': ('Number one: when your car is on its roof, walk to the side and '
                      'push it back over, and it lands upright on its wheels.'),
        'lesson': {
            'kind': 'mechanic',
            'trigger': 'when your car is left upside down on its roof',
            'learned': 'you can push a flipped car back onto its wheels by hand',
            'how': 'walk to the roof side and push the shell over',
            'result': 'the car rocks back and lands upright on its wheels',
            'why_not_obvious': ('most players call a new car or reload instead of '
                                'trying to push it'),
            'applies_to': 'any small vehicle you can reach on foot',
        },
        'context': {
            'starts_at': 0.0,
            'problem': 'the beige car is on its roof with the wheels in the air',
            'onset': 2.4,
            'consequence': 4.6,
            'ends_at': 7.8,
            'observation': 'frame zero shows the roof, the road and the player walking in',
        },
        'happening': {
            'before': 'the car is upside down on its roof',
            'onset': 2.4,
            'consequence': 4.6,
        },
        'cuts': [[100.0, 107.8]],
    }
    value.update(over)
    return value


class LessonText(unittest.TestCase):
    def test_a_decision_with_a_trigger_method_and_correction_passes(self):
        row = lesson.lesson(item(), CONTRACT)
        self.assertTrue(row['passed'], row['issues'])
        self.assertEqual(row['score'], 100)
        self.assertTrue(all(row['flags'].values()))

    def test_a_description_without_a_situation_is_refused(self):
        bad = item(lesson={**item()['lesson'], 'trigger': 'GTA 6 gym'})
        row = lesson.lesson(bad, CONTRACT)
        self.assertFalse(row['passed'])
        self.assertTrue(any('situation' in issue or 'topic' in issue for issue in row['issues']))

    def test_a_tautology_is_refused(self):
        bad = item(lesson={
            'kind': 'tip',
            'trigger': 'when you are inside the gym',
            'learned': "the deadlift is the gym's main strength lift",
            'how': 'load the bar and pull one rep',
            'result': 'you stand locked out with the bar',
            'why_not_obvious': 'most players never touch the bar at all',
            'applies_to': 'every gym in the city',
        }, narration=('Number five: the deadlift is the gym\'s main strength lift, '
                      'so load the bar and pull one rep; you stand locked out with the bar.'))
        row = lesson.lesson(bad, CONTRACT)
        self.assertFalse(row['passed'])
        self.assertTrue(any('tautology' in issue for issue in row['issues']))

    def test_a_lesson_with_no_wrong_default_is_refused(self):
        bad = item(lesson={**item()['lesson'],
                           'why_not_obvious': 'pushing a flipped car works well'})
        row = lesson.lesson(bad, CONTRACT)
        self.assertFalse(row['passed'])
        self.assertTrue(any('default' in issue for issue in row['issues']))

    def test_a_normal_fight_cannot_be_dressed_up_as_a_lesson(self):
        # The beach brawl: a mechanic statement with no default to correct and
        # no situation the viewer would recognise.
        bad = item(
            narration=('Number three: the beach brawl has me throwing guys into the sand. '
                       'One guy rushes in and swings, I duck, throw him down.'),
            lesson={
                'kind': 'mechanic',
                'trigger': 'when you are in a fight',
                'learned': 'you can duck a melee swing and throw the attacker down',
                'how': 'let him close in, duck under the swing, then throw',
                'result': 'he drops into the sand',
                'why_not_obvious': 'fighting is fighting',
                'applies_to': 'any fight',
            },
            context={'starts_at': 0.0, 'problem': 'a man is already swinging at the player',
                     'onset': 2.4, 'consequence': 4.0, 'ends_at': 6.0,
                     'observation': 'frame zero shows two men already grappling on the sand'})
        row = lesson.lesson(bad, CONTRACT)
        self.assertFalse(row['passed'])

    def test_the_narration_must_set_up_the_situation_before_the_action(self):
        bad = item(narration=('Number one: I push the car back over and it lands upright '
                              'on its wheels.'))
        row = lesson.lesson(bad, CONTRACT)
        self.assertFalse(row['passed'])
        self.assertTrue(any('set up the situation' in issue for issue in row['issues']))


class LessonContext(unittest.TestCase):
    def test_a_clip_that_opens_after_the_setup_is_refused(self):
        bad = item(context={**item()['context'], 'starts_at': 2.5})
        row = lesson.lesson(bad, CONTRACT)
        self.assertFalse(row['passed'])
        self.assertTrue(any('opens' in issue for issue in row['issues']))

    def test_less_than_two_seconds_of_setup_is_refused(self):
        bad = item(context={**item()['context'], 'onset': 1.2})
        row = lesson.lesson(bad, CONTRACT)
        self.assertFalse(row['passed'])
        self.assertTrue(any('setup' in issue for issue in row['issues']))

    def test_the_result_must_land_before_the_item_ends(self):
        bad = item(context={**item()['context'], 'ends_at': 4.8})
        row = lesson.lesson(bad, CONTRACT)
        self.assertFalse(row['passed'])
        self.assertTrue(any('result lands' in issue for issue in row['issues']))

    def test_context_must_agree_with_the_measured_happening(self):
        bad = item(happening={'before': 'a bus is parked at the kerb',
                              'onset': 0.8, 'consequence': 2.0})
        row = lesson.lesson(bad, CONTRACT)
        self.assertFalse(row['passed'])
        self.assertTrue(any('disagree' in issue or 'different situations' in issue
                            for issue in row['issues']))

    def test_a_missing_context_block_is_refused(self):
        bad = item()
        del bad['context']
        row = lesson.lesson(bad, CONTRACT)
        self.assertFalse(row['passed'])
        self.assertTrue(any('context block' in issue for issue in row['issues']))


class ScriptDistinctness(unittest.TestCase):
    def test_five_items_teaching_five_decisions_pass(self):
        rows = [item(rank, name=f'item {rank}') for rank in range(1, 6)]
        # Give each a genuinely different decision.
        triggers = [
            'when your car is upside down on its roof',
            'when a shopkeeper is standing behind the counter',
            'when you need a car and the street is empty',
            'when the police are chasing you on foot',
            'when your health bar is nearly empty at night',
        ]
        learned = [
            'you can push a flipped car back onto its wheels by hand',
            'you can rob the till without firing a shot',
            'you can take any parked car by opening the door',
            'you can break the chase by entering a shop',
            'you can refill health at a vending machine',
        ]
        for rank, row in enumerate(rows):
            row['lesson'] = {**row['lesson'], 'trigger': triggers[rank],
                             'learned': learned[rank]}
            row['narration'] = (
                'Number %d: %s, %s, so %s.' %
                (rank + 1, triggers[rank], row['lesson']['how'],
                 row['lesson']['result'].rstrip('.')))
        report = lesson.audit(rows, CONTRACT)
        self.assertTrue(report['passed'], report['issues'])

    def test_two_items_teaching_the_same_decision_are_refused(self):
        rows = [item(1), item(2)]
        report = lesson.audit(rows, CONTRACT)
        self.assertFalse(report['passed'])
        self.assertTrue(any('same lesson' in issue for issue in report['issues']))


class ShippedItems(unittest.TestCase):
    """The four items the user rejected must not pass the new gate."""

    def test_range_and_deadlift_and_brawl_fail(self):
        shipped = json.loads((ROOT / 'outputs' / 'top5' /
                              '20261128-234340-479939-five-things' / 'episode.json')
                             .read_text(encoding='utf-8-sig'))
        report = lesson.audit(shipped['moments'], CONTRACT)
        failed = {row['rank'] for row in report['items'] if not row['passed']}
        self.assertIn(3, failed)
        self.assertIn(4, failed)
        self.assertIn(5, failed)


if __name__ == '__main__':
    unittest.main()
