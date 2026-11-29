import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import style_reference
import top5_engine


def moment(**overrides):
    base = {'name': 'Test moment', 'cuts': [[0, 12]], 'payoff_window': [4, 9]}
    base.update(overrides)
    return base


class CaptionChunks(unittest.TestCase):
    def test_equal_word_counts_keep_the_heard_clock(self):
        heard = [{'text': 'top', 'start': 0.0, 'end': 0.2},
                 {'text': 'five', 'start': 0.2, 'end': 0.5}]
        rows = style_reference.align_words('Top five', heard)
        self.assertEqual([row['start'] for row in rows], [0.0, 0.2])
        self.assertEqual([row['text'] for row in rows], ['Top', 'five'])

    def test_mismatched_word_counts_interpolate_without_dropping_words(self):
        heard = [{'text': 'a', 'start': 0.0, 'end': 0.4},
                 {'text': 'b', 'start': 0.4, 'end': 1.0}]
        rows = style_reference.align_words('one two three four', heard)
        self.assertEqual([row['text'] for row in rows], ['one', 'two', 'three', 'four'])
        self.assertAlmostEqual(rows[0]['start'], 0.0)
        self.assertAlmostEqual(rows[-1]['end'], 1.0)

    def test_missing_speech_returns_nothing_instead_of_inventing_timings(self):
        self.assertEqual(style_reference.align_words('one two', []), [])

    def test_a_quick_line_is_held_instead_of_folded_into_a_wide_line(self):
        words = [{'text': 'A', 'start': 0.0, 'end': 0.1},
                 {'text': 'LOT', 'start': 0.1, 'end': 0.18},
                 {'text': 'HERE', 'start': 0.18, 'end': 1.2}]
        rows = style_reference.caption_chunks(words)
        self.assertEqual([row['text'] for row in rows], ['A LOT', 'HERE'])
        self.assertAlmostEqual(rows[0]['end'] - rows[0]['start'],
                               style_reference.CAPTION_MIN_SECONDS, places=3)
        self.assertGreaterEqual(rows[1]['start'] - rows[0]['end'], 0.04)

    def test_fast_words_keep_the_measured_width_band(self):
        tokens = ['Number', 'three:', 'Speed', 'throws', 'a', 'girl', 'out',
                  'of', 'a', 'plane', 'mid-heist.']
        words = [{'text': token, 'start': index * 0.25, 'end': index * 0.25 + 0.2}
                 for index, token in enumerate(tokens)]
        rows = style_reference.caption_chunks(words)
        self.assertTrue(all(len(row['text'].split()) <= 3 for row in rows))
        self.assertTrue(all(style_reference.estimate_width(row['text'])
                            <= style_reference.CAPTION_MAX_WIDTH for row in rows))

    def test_a_lowercase_connector_may_join_a_third_word(self):
        words = [{'text': 'GIRL', 'start': 0.0, 'end': 0.3},
                 {'text': 'OUT', 'start': 0.3, 'end': 0.6},
                 {'text': 'OF', 'start': 0.6, 'end': 0.9},
                 {'text': 'A', 'start': 0.9, 'end': 1.2},
                 {'text': 'PLANE', 'start': 1.2, 'end': 1.8}]
        rows = style_reference.caption_chunks(words)
        self.assertEqual([row['text'] for row in rows], ['GIRL OUT OF', 'A PLANE'])

    def test_chunks_stay_at_two_words_and_hard_cut(self):
        words = [{'text': token, 'start': index * 0.3, 'end': index * 0.3 + 0.25}
                 for index, token in enumerate(['this', 'is', 'one', 'longer', 'line'])]
        rows = style_reference.caption_chunks(words)
        self.assertTrue(all(len(row['text'].split()) <= 2 for row in rows))
        self.assertEqual(rows[0]['text'], 'THIS IS')
        self.assertLess(rows[0]['end'], rows[1]['start'])
        self.assertGreaterEqual(rows[1]['start'] - rows[0]['end'], 0.04)


class PayoffWindows(unittest.TestCase):
    def test_caption_band_keeps_its_fraction_of_the_gameplay_pane(self):
        self.assertEqual(style_reference.caption_top(False), 1160)
        split = style_reference.caption_top(True)
        self.assertEqual(split, 1526)
        self.assertGreater(split, 1235)  # clears the split-layout checklist
        self.assertLess(split + style_reference.CAPTION_HEIGHT, 1920)


    def test_payoff_maps_onto_the_source_cut_it_belongs_to(self):
        found = style_reference._edited_to_source(
            {'cuts': [[0, 6], [42, 53]], 'payoff_window': [7, 16.5]})
        self.assertAlmostEqual(found[1], 43.0)
        self.assertAlmostEqual(found[2], 52.5)

    def test_cold_open_is_a_single_unbroken_shot_centred_on_the_payoff(self):
        window = style_reference.cold_open_window(
            {'cuts': [[0, 6], [42, 53]], 'payoff_window': [7, 16.5], 'name': 'x'})
        self.assertEqual(len(window), 2)
        self.assertGreaterEqual(window[0], 42)
        self.assertLessEqual(window[1], 53)
        self.assertGreaterEqual(window[1] - window[0], 2.0)
        self.assertLessEqual(window[1] - window[0], 3.0)
        self.assertAlmostEqual(sum(window) / 2, 47.75, places=2)

    def test_cold_open_refuses_a_clip_without_two_seconds(self):
        with self.assertRaises(ValueError):
            style_reference.cold_open_window(
                {'cuts': [[10, 11.2]], 'payoff_window': [0.2, 1.0], 'name': 'short'})


class OpeningLanguage(unittest.TestCase):
    def test_topic_comes_from_the_title(self):
        self.assertEqual(style_reference.topic_from_title('GTA 6 CRAZY MOMENTS'), 'CRAZY')
        self.assertEqual(style_reference.topic_from_title('GTA 6 NPC ROASTS'), 'NPC ROASTS')

    def test_spoken_opening_names_the_topic_in_one_line(self):
        self.assertEqual(style_reference.opening_line('npc roasts'),
                         'Top 5 GTA 6 npc roasts moments.')

    def test_heading_colours_only_the_topic(self):
        markup = style_reference.heading_html('TOP 5 GTA 6', 'CRAZY', 'MOMENTS')
        self.assertEqual(markup, 'TOP 5 GTA 6 <span class="kw">CRAZY</span> MOMENTS')

    def test_listicle_intro_must_copy_the_reference_promise(self):
        style_reference.check_listicle_intro(
            "In GTA 6, I won't spoil anything, but here's five things I learned.")
        with self.assertRaises(ValueError):
            style_reference.check_listicle_intro('Five things about GTA 6.')
        with self.assertRaises(ValueError):
            style_reference.check_listicle_intro('In GTA 6 here are five things.')


class ListicleOpening(unittest.TestCase):
    def episode(self, opening="In GTA 6, five things, no spoilers.", **moment):
        base = {'rank': 1, 'name': 'Test item', 'source': 's1',
                'cuts': [[10.0, 22.0]], 'payoff_window': [3.0, 7.0], 'focus': 50}
        base.update(moment)
        return {'content_type': 'five_things', 'moments': [base],
                'listicle': {'opening_line': opening}}

    def test_builds_a_two_to_three_second_hook_from_the_first_item(self):
        config = top5_engine.listicle_opening(self.episode())
        self.assertEqual(config['format'], 'listicle')
        self.assertEqual(config['cold_open']['source'], 's1')
        start, end = config['cold_open']['cuts'][0]
        self.assertGreaterEqual(end - start, 2.0)
        self.assertLessEqual(end - start, 3.0)
        self.assertEqual(config['cold_open']['narration'], 'In GTA 6, five things, no spoilers.')
        self.assertNotIn('heading', config)

    def test_the_hook_never_requires_or_invents_a_gunshot(self):
        config = top5_engine.listicle_opening(self.episode())
        self.assertNotIn('gunshot', config['cold_open'])
        self.assertNotIn('observation', config['cold_open'])

    def test_refuses_an_opening_that_does_not_copy_the_promise(self):
        with self.assertRaises(ValueError):
            top5_engine.listicle_opening(self.episode(opening='Five things about GTA 6.'))

    def test_refuses_a_hook_without_two_seconds_of_continuous_footage(self):
        with self.assertRaises(ValueError):
            top5_engine.listicle_opening(
                self.episode(cuts=[[10.0, 11.2]], payoff_window=[0.2, 1.0]))


if __name__ == '__main__':
    unittest.main()
