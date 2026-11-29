"""A rejected clip must never come back under a new title or re-cut."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

import rejections

URL = 'https://www.twitch.tv/zoreee/clip/TenuousDependableBananaMingLee-KqfjPnql33RIJzBg'
SHA = 'b' * 64


class RejectionLedgerTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / 'rejected.json'
        self.entry = rejections.add(url=URL, sha256=SHA, event_key='wedge-one',
                                    reason='Only a low-speed wedge; no consequence.',
                                    ledger_path=self.path)

    def tearDown(self):
        self.folder.cleanup()

    def test_a_rejection_needs_a_reason(self):
        with self.assertRaisesRegex(ValueError, 'why this clip was rejected'):
            rejections.add(url=URL, reason='  ', ledger_path=self.path)

    def test_a_rejection_needs_an_identity(self):
        with self.assertRaisesRegex(ValueError, 'URL, a file SHA-256 or an event key'):
            rejections.add(reason='No visible ending', ledger_path=self.path)

    def test_the_same_url_is_refused_after_a_query_or_trailing_slash(self):
        with self.assertRaisesRegex(ValueError, 'user-rejection ledger'):
            rejections.require_clear(
                {'id': 'copy', 'url': URL + '/?filter=clips&range=24hr'},
                ledger_path=self.path)

    def test_the_same_file_is_refused_under_a_new_url(self):
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            rejections.require_clear(
                {'id': 'copy', 'url': 'https://www.twitch.tv/other/clip/Repost', 'sha256': SHA},
                ledger_path=self.path)

    def test_the_same_event_is_refused_from_a_different_upload(self):
        with self.assertRaisesRegex(ValueError, 'event key'):
            rejections.require_clear(
                {'id': 'other', 'url': 'https://www.twitch.tv/another/clip/Thing',
                 'sha256': 'c' * 64},
                {'event_key': 'wedge-one'}, ledger_path=self.path)

    def test_a_different_event_is_clear(self):
        self.assertTrue(rejections.require_clear(
            {'id': 'fresh', 'url': 'https://www.twitch.tv/streamer/clip/RealEvent',
             'sha256': 'd' * 64}, {'event_key': 'real-event'}, ledger_path=self.path))

    def test_reporting_again_keeps_the_first_time_and_updates_the_reason(self):
        saved = rejections.add(url=URL, reason='Still a weak wedge.', ledger_path=self.path)
        self.assertEqual(saved['rejected_at'], self.entry['rejected_at'])
        self.assertIn('Still a weak wedge', rejections.load(self.path)['rejections'][0]['reason'])

    def test_a_rejection_is_cleared_by_an_explicit_new_ledger_only(self):
        other = Path(self.folder.name) / 'empty.json'
        self.assertTrue(rejections.require_clear(
            {'id': 'fresh', 'url': URL, 'sha256': SHA}, {'event_key': 'wedge-one'},
            ledger_path=other))


if __name__ == '__main__':
    unittest.main()
