import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

import tempfile
import unittest

import discovery


class FindingsNeedEvidence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_youtube_long_form_needs_publish_date_and_duration(self):
        with self.assertRaisesRegex(ValueError, 'publish_date, duration'):
            discovery.record('youtube', 'long_form', 'https://youtu.be/abc',
                             {'video_id': 'abc'}, root=self.root)

    def test_no_date_means_no_finding(self):
        with self.assertRaises(ValueError):
            discovery.record('youtube', 'long_form', 'https://youtu.be/abc',
                             {'video_id': 'abc', 'duration': 600}, root=self.root)

    def test_twitch_clip_needs_slug_and_offset(self):
        with self.assertRaisesRegex(ValueError, 'clip_slug'):
            discovery.record('twitch', 'clip_pages', 'https://twitch.tv/x/clip/y',
                             {'offset': 12}, root=self.root)
        row = discovery.record('twitch', 'clip_pages',
                               'https://twitch.tv/x/clip/y',
                               {'clip_slug': 'y', 'offset': 12}, root=self.root)
        self.assertEqual(row['clip_slug'], 'y')

    def test_live_capture_records_start_and_capture_time(self):
        with self.assertRaisesRegex(ValueError, 'utc_start, capture_time'):
            discovery.record('twitch', 'live', 'https://twitch.tv/x',
                             {'stream_id': '1', 'channel': 'x'}, root=self.root)
        row = discovery.record('twitch', 'live', 'https://twitch.tv/x',
                               {'stream_id': '1', 'channel': 'x',
                                'utc_start': '2026-11-25T00:00:00Z',
                                'capture_time': '2026-11-25T01:00:00Z'}, root=self.root)
        self.assertEqual(row['channel'], 'x')

    def test_reddit_link_records_author_and_timestamp(self):
        with self.assertRaisesRegex(ValueError, 'author, timestamp'):
            discovery.record('reddit', 'post_links', 'https://redd.it/abc',
                             {'post_id': 'abc'}, root=self.root)

    def test_url_is_mandatory(self):
        with self.assertRaisesRegex(ValueError, 'real URL'):
            discovery.record('x', 'status_links', '',
                             {'status_id': '1', 'author': 'a', 'timestamp': 'now'},
                             root=self.root)

    def test_unknown_method_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'Unknown source method'):
            discovery.record('twitch', 'chat_scrape', 'https://twitch.tv/x',
                             {'stream_id': '1'}, root=self.root)

    def test_rerun_does_not_inflate_the_count(self):
        fields = {'video_id': 'abc', 'publish_date': '2026-11-24T20:00:00Z',
                  'duration': 61}
        discovery.record('youtube', 'long_form', 'https://youtu.be/abc', fields,
                         root=self.root)
        discovery.record('youtube', 'long_form', 'https://youtu.be/abc', fields,
                         root=self.root)
        self.assertEqual(len(discovery.distinct(root=self.root)), 1)


if __name__ == '__main__':
    unittest.main()
