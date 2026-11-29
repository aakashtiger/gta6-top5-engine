"""Editorial lint: pacing, hooks, packaging, outliers and metric vocabulary.

The rule these tests protect: the lint informs, it does not judge, and it never
fills a missing platform number with a guess.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from editorial import hooks, metrics, outliers, packaging, pacing, review_episode, review_packaging
from editorial import _caption_intro, _opening_line


class PacingTest(unittest.TestCase):
    def test_clean_short_script_has_no_findings(self):
        report = pacing.lint([
            {'text': 'The pan snaps at the handle.', 'role': 'hook'},
            {'text': 'I grip the cold metal and lift it.', 'role': 'item'},
        ])
        self.assertTrue(report['ok'])
        self.assertEqual(report['findings'], [])
        self.assertEqual(report['words_per_second'], 3.0)
        self.assertEqual(len(report['lines']), 2)

    def test_late_hook_is_flagged(self):
        report = pacing.lint([{'text': 'This opening line runs far too long before it says anything useful at all.', 'role': 'hook'}])
        codes = {row['code'] for row in report['findings']}
        self.assertIn('hook_lands_late', codes)
        self.assertFalse(report['ok'])

    def test_filler_opening_is_flagged(self):
        report = pacing.lint(['Hey guys welcome back to the channel.'])
        codes = {row['code'] for row in report['findings']}
        self.assertIn('filler_opening', codes)

    def test_length_miss_is_reported_against_the_format_window(self):
        report = pacing.lint(['One short line.'], target_seconds=[35, 90])
        codes = {row['code'] for row in report['findings']}
        self.assertIn('length_miss', codes)

    def test_enforce_turns_findings_into_an_error_only_when_called(self):
        report = pacing.lint(['Hey guys welcome back to the channel.'])
        self.assertFalse(report['ok'])
        with self.assertRaises(ValueError):
            pacing.enforce(report)
        clean = pacing.lint(['Short concrete line.'])
        self.assertTrue(clean['ok'])
        self.assertEqual(pacing.enforce(clean), clean)


class HookTest(unittest.TestCase):
    def test_empty_hook_is_explicit(self):
        report = hooks.score_hook('')
        self.assertEqual(report['verdict'], 'empty')
        self.assertEqual(report['score'], 0)
        self.assertIn('not a prediction', report['note'])

    def test_weak_hook_names_what_to_fix(self):
        report = hooks.score_hook('Stuff happens sometimes maybe.')
        self.assertIn(report['verdict'], ('weak', 'rework'))
        self.assertIn('advice', report)
        self.assertTrue(report['advice'])

    def test_specific_address_and_stakes_score_higher(self):
        report = hooks.score_hook('This $9 pan saved my 20-minute breakfast.')
        self.assertGreaterEqual(report['score'], 50)
        self.assertEqual(set(report['dimensions']),
                         {'specificity', 'address', 'stakes', 'curiosity', 'brevity'})

    def test_score_is_never_presented_as_a_prediction(self):
        for text in ('', 'Stuff happens.', 'This $9 pan saved my breakfast.'):
            self.assertIn('Advisory', hooks.score_hook(text)['note'])


class PackagingTest(unittest.TestCase):
    def test_clean_caption_passes(self):
        report = packaging.lint_caption(
            'Five kitchen finds that actually work. Not affiliated with any brand. '
            '#kitchen #finds #tested',
            preview_chars=125, hashtags=3)
        self.assertTrue(report['ok'])
        self.assertEqual(len(report['hashtags']), 3)

    def test_preview_cut_and_hashtag_count_are_warnings(self):
        report = packaging.lint_caption('x' * 200, preview_chars=125, hashtags=5,
                                        disclosure_required=False)
        codes = {row['code']: row['severity'] for row in report['findings']}
        self.assertEqual(codes.get('preview_cut'), 'warn')
        self.assertEqual(codes.get('hashtag_count'), 'warn')
        self.assertTrue(report['ok'])

    def test_missing_disclosure_is_an_error(self):
        report = packaging.lint_caption('A caption with no disclosure.', hashtags=0)
        codes = {row['code'] for row in report['findings'] if row['severity'] == 'error'}
        self.assertIn('missing_disclosure', codes)
        self.assertFalse(report['ok'])

    def test_caption_over_platform_limit_is_an_error(self):
        report = packaging.lint_caption('x' * 2300, max_chars=2200, disclosure_required=False)
        self.assertFalse(report['ok'])

    def test_empty_title_and_long_title(self):
        self.assertFalse(packaging.lint_title('')['ok'])
        report = packaging.lint_title('A title that is far too long for the feed ' * 3)
        self.assertTrue(any(row['code'] == 'title_too_long' for row in report['findings']))

    def test_review_packaging_shapes_title_and_caption(self):
        contract = {'id': 'gaming-top5',
                    'packaging': {'caption_preview_chars': 125, 'hashtags': 3,
                                  'title_max_chars': 60, 'disclosure': 'fan edit'}}
        report = review_packaging({'title': 'GTA 6 CRAZY MOMENTS'}, 'Top 5 crazy moments. Fan edit.',
                                  contract)
        self.assertEqual(report['format'], 'gaming-top5')
        self.assertIn('title', report)
        self.assertIn('caption', report)
        self.assertTrue(report['advisory'])

    def test_explainer_copy_opens_on_its_own_promise_not_the_top5_template(self):
        episode = {'content_type': 'explainer', 'title': 'The GTA 6 stash loop',
                   'explainer': {'opening_line': "Here's the GTA 6 stash loop in five steps."}}
        self.assertEqual(_opening_line(episode),
                         "Here's the GTA 6 stash loop in five steps.")
        self.assertEqual(_caption_intro(episode),
                         "Here's the GTA 6 stash loop in five steps.")
        self.assertNotIn('Top 5', _caption_intro(episode))


class OutlierTest(unittest.TestCase):
    def items(self):
        rows = []
        for views in (100, 100, 100, 100):
            rows.append({'url': 'https://example.com/a' + str(views), 'channel': 'A',
                         'title': 'kitchen pan test', 'views': views})
        rows.append({'url': 'https://example.com/hit', 'channel': 'A',
                     'title': 'kitchen pan hack result', 'views': 500})
        for views in (10, 20, 30):
            rows.append({'url': 'https://example.com/b' + str(views), 'channel': 'B',
                         'title': 'garden soil', 'views': views})
        rows.append({'url': 'https://example.com/nochannel', 'title': 'unknown creator',
                     'views': 900})
        return rows

    def test_thin_channel_is_skipped_not_scored(self):
        report = outliers.rank(self.items(), min_sample=4)
        skipped = {row['channel'] for row in report['skipped_channels']}
        self.assertIn('B', skipped)
        self.assertNotIn('A', skipped)

    def test_multiple_over_channel_median_ranks_the_hit(self):
        report = outliers.rank(self.items(), min_sample=4)
        top = report['ranked'][0]
        self.assertEqual(top['url'], 'https://example.com/hit')
        self.assertEqual(top['outlier']['multiple'], 5.0)
        self.assertEqual(top['outlier']['channel_median'], 100.0)

    def test_no_channel_identity_stays_unclassified(self):
        report = outliers.rank(self.items(), min_sample=4)
        unclassified = {row['url'] for row in report['unclassified']}
        self.assertIn('https://example.com/nochannel', unclassified)

    def test_over_index_needs_enough_ranked_rows(self):
        self.assertEqual(outliers.over_index([]), [])
        self.assertEqual(outliers.over_index([{'title': 'one'}]), [])


class MetricsTest(unittest.TestCase):
    def test_vocabulary_defines_every_metric_once(self):
        rows = metrics.vocabulary()
        ids = [row['id'] for row in rows]
        self.assertEqual(len(ids), len(set(ids)))
        for expected in ('hold_at_3s', 'sends_per_reach', 'non_follower_reach',
                         'follows_per_reach', 'views_per_hour', 'outlier_multiple'):
            self.assertIn(expected, ids)
            row = next(item for item in rows if item['id'] == expected)
            self.assertTrue(row['formula'] and row['why'])

    def test_no_samples_names_every_gap(self):
        report = metrics.summarize([])
        self.assertEqual(report['measured'], {})
        self.assertEqual(len(report['unmeasured']), 6)
        self.assertTrue(all(row['why'] for row in report['unmeasured']))

    def test_one_sample_cannot_measure_growth(self):
        report = metrics.summarize([{'observed_at': '2026-11-22T10:00:00+00:00', 'views': 40}])
        self.assertNotIn('views_per_hour', report['measured'])
        why = {row['metric']: row['why'] for row in report['unmeasured']}
        self.assertIn('two samples', why['views_per_hour'])

    def test_two_samples_measure_views_per_hour(self):
        report = metrics.summarize([
            {'observed_at': '2026-11-22T08:00:00+00:00', 'views': 100},
            {'observed_at': '2026-11-22T10:00:00+00:00', 'views': 160},
        ])
        self.assertEqual(report['measured']['views_per_hour'], 30.0)

    def test_reach_metrics_need_both_fields(self):
        report = metrics.summarize([{'observed_at': '2026-11-22T10:00:00+00:00',
                                     'views': 160, 'hold_at_3s': 0.55,
                                     'sends': 12, 'reach': 1000,
                                     'non_follower_reach': 700, 'follows': 5,
                                     'channel_median': 100}])
        measured = report['measured']
        self.assertEqual(measured['hold_at_3s'], 0.55)
        self.assertEqual(measured['sends_per_reach'], 0.012)
        self.assertEqual(measured['non_follower_reach'], 0.7)
        self.assertEqual(measured['follows_per_reach'], 0.005)
        self.assertEqual(measured['outlier_multiple'], 1.6)


class ReviewEpisodeTest(unittest.TestCase):
    def test_silent_contract_skips_script_and_hook(self):
        contract = {'id': 'native-moment', 'category': 'gaming',
                    'applicability': {'narration': False, 'hook': False},
                    'script': {'narration': False},
                    'packaging': {'caption_preview_chars': 125, 'hashtags': 3,
                                  'title_max_chars': 60, 'disclosure': ''}}
        report = review_episode({'title': 'GTA 6 CRAZY MOMENTS', 'content_type': 'top5'}, contract)
        self.assertFalse(report['narration'])
        self.assertIn('skipped', report['pacing'])
        self.assertIn('skipped', report['hook'])
        self.assertTrue(report['advisory'])

    def test_real_gaming_contract_reports_pacing(self):
        import formats
        contract = formats.contract('gaming-top5')
        episode = {'title': 'GTA 6 CRAZY MOMENTS', 'content_type': 'top5',
                   'moments': [{'rank': 5, 'narration': 'Number five, the car flips over the rail.'}]}
        report = review_episode(episode, contract)
        self.assertTrue(report['available'])
        self.assertEqual(report['format'], 'gaming-top5')
        self.assertTrue(report['pacing']['lines'])
        self.assertTrue(report['advisory'])

    def test_unknown_content_type_is_not_reviewed(self):
        report = review_episode({'content_type': 'podcast'})
        self.assertFalse(report['available'])
        self.assertIn('reason', report)


if __name__ == '__main__':
    unittest.main()
