import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

import tempfile
import unittest

import source_coverage as cov


class CoverageLedger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def fill(self):
        for spec in cov.REQUIRED:
            cov.record(spec['platform'], spec['method'], 'checked', count=1,
                       detail='scanned the real page', root=self.root)

    def test_every_source_table_row_is_required(self):
        pairs = {(spec['platform'], spec['method']) for spec in cov.REQUIRED}
        self.assertEqual(pairs, {
            ('twitch', 'live'), ('twitch', 'vod_list'), ('twitch', 'clip_pages'),
            ('youtube', 'live'), ('youtube', 'long_form'), ('youtube', 'shorts'),
            ('reddit', 'post_links'), ('x', 'status_links')})

    def test_zero_result_must_say_what_was_scanned(self):
        with self.assertRaisesRegex(ValueError, 'what it actually scanned'):
            cov.record('twitch', 'clip_pages', 'checked', count=0, root=self.root)

    def test_zero_result_with_detail_is_a_real_check(self):
        row = cov.record('twitch', 'clip_pages', 'checked', count=0,
                         detail='opened 30 live channels, 0 clips in the last 24 h',
                         root=self.root)
        self.assertEqual(row['count'], 0)
        self.assertEqual(row['gotcha'], 'clips are already edited - run the overlay check')

    def test_blocked_source_needs_the_real_error(self):
        with self.assertRaisesRegex(ValueError, 'real error'):
            cov.record('reddit', 'post_links', 'blocked', root=self.root)
        row = cov.record('reddit', 'post_links', 'blocked',
                         error='HTTP 403 text/html from /r/GTA6/new.json',
                         root=self.root)
        self.assertIn('403', row['error'])

    def test_unknown_method_cannot_be_invented(self):
        with self.assertRaisesRegex(ValueError, 'Unknown source method'):
            cov.record('tiktok', 'feed', 'checked', count=3, root=self.root)

    def test_unchecked_methods_stay_pending(self):
        cov.record('twitch', 'clip_pages', 'checked', count=4,
                   detail='per-channel clip pages', root=self.root)
        state = cov.summary(root=self.root)
        self.assertEqual(state['checked'], 1)
        self.assertEqual(state['gaps'], len(cov.REQUIRED) - 1)
        self.assertIn('Twitch live: directory by game, then channel hop', state['pending'])

    def test_supply_claim_is_refused_until_every_method_is_checked(self):
        cov.record('twitch', 'clip_pages', 'checked', count=1,
                   detail='per-channel clip pages', root=self.root)
        with self.assertRaisesRegex(RuntimeError, 'never.*checked'):
            cov.require_complete(root=self.root)

    def test_complete_coverage_passes(self):
        self.fill()
        state = cov.require_complete(root=self.root)
        self.assertEqual(state['gaps'], 0)
        self.assertEqual(state['checked'], len(cov.REQUIRED))

    def test_latest_row_wins_without_losing_history(self):
        cov.record('x', 'status_links', 'blocked', error='login required', root=self.root)
        cov.record('x', 'status_links', 'checked', count=2,
                   detail='opened two status links in the browser', root=self.root)
        text = (self.root / 'data' / 'source-coverage.json').read_text(encoding='utf-8')
        self.assertEqual(len([line for line in text.splitlines() if line.strip()]), 2)
        self.assertEqual(cov.latest(root=self.root)[('x', 'status_links')]['status'], 'checked')


if __name__ == '__main__':
    unittest.main()
