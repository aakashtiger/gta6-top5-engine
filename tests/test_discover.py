import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

import unittest
from unittest.mock import patch

import discover


def video(vid, age, views, duration, owner='@creator', badge='DEFAULT'):
    return {'videoRenderer': {
        'videoId': vid,
        'title': {'runs': [{'text': 'GTA 6 moment'}]},
        'publishedTimeText': {'simpleText': age},
        'viewCountText': {'simpleText': views},
        'lengthText': {'simpleText': duration},
        'thumbnailOverlays': [{'thumbnailOverlayTimeStatusRenderer': {'text': badge}}],
        'ownerText': {'runs': [{'navigationEndpoint': {
            'browseEndpoint': {'canonicalBaseUrl': owner}}}]}}}


PAGE = {'contents': [
    video('aaaaaaaaaaa', '3h ago', '18,766 views', '1:56:40'),
    video('bbbbbbbbbbb', '13 hours ago', '2.1 million views', '0:42', badge='SHORTS'),
    {'shortsLockupViewModel': {
        'entityId': 'shorts-shelf-item-ccccccccccc',
        'accessibilityText': 'Lucia shot first, 346 views - play Short'}},
]}


class Parsing(unittest.TestCase):
    def test_relative_times_become_hours(self):
        self.assertEqual(discover._age_hours('3h ago'), 3)
        self.assertEqual(discover._age_hours('13 hours ago'), 13)
        self.assertEqual(discover._age_hours('Streamed 2 days ago'), 48)
        self.assertEqual(discover._age_hours('4 weeks ago'), 672)
        self.assertIsNone(discover._age_hours(''))

    def test_view_counts_are_real_numbers(self):
        self.assertEqual(discover._view_count('18,766 views'), 18766)
        self.assertEqual(discover._view_count('2.1 million views'), 2_100_000)
        self.assertEqual(discover._view_count('20 thousand views'), 20_000)
        self.assertIsNone(discover._view_count('no views shown'))

    def test_durations(self):
        self.assertEqual(discover._seconds('1:56:40'), 7000)
        self.assertEqual(discover._seconds('0:42'), 42)
        self.assertIsNone(discover._seconds(''))

    def test_tiles_carry_time_views_and_channel(self):
        with patch.object(discover, '_page_json', return_value=PAGE):
            items = discover._items('https://www.youtube.com/results?search_query=gta+6')
        first = items[0]
        self.assertEqual(first['id'], 'aaaaaaaaaaa')
        self.assertEqual(first['age_hours'], 3)
        self.assertEqual(first['views'], 18766)
        self.assertEqual(first['duration'], 7000)
        self.assertEqual(first['channel'], '/@creator')
        self.assertFalse(first['is_short'])
        self.assertTrue(items[1]['is_short'])          # 42 s tile
        self.assertTrue(items[2]['is_short'])          # shorts lockup
        self.assertEqual(items[2]['id'], 'ccccccccccc')
        self.assertEqual(items[2]['views'], 346)

    def test_failed_page_is_empty_not_invented(self):
        with patch.object(discover, '_page_json', return_value=None):
            self.assertEqual(discover._items('https://www.youtube.com/x'), [])

    def test_page_ids_dedupe_and_ignore_junk(self):
        tree = {'a': {'videoId': 'aaaaaaaaaaa'}, 'b': [{'videoId': 'aaaaaaaaaaa'},
                                                       {'videoId': 'bbbbbbbbbbb'},
                                                       {'videoId': 'short'}]}
        with patch.object(discover, '_page_json', return_value=tree):
            self.assertEqual(discover._page_ids('https://www.youtube.com/x'),
                             ['aaaaaaaaaaa', 'bbbbbbbbbbb'])


class SearchUsesRealFilters(unittest.TestCase):
    """Regression: yt-dlp drops `sp`, which is what made "recent" searches all-time."""

    def test_date_sorted_week_filter_is_in_the_url(self):
        url = discover._search_url('gta 6', discover.SP_DATE_WEEK)
        self.assertIn('search_query=gta%206', url)
        self.assertIn('sp=' + discover.SP_DATE_WEEK, url)

    def test_long_form_asks_for_both_date_sorted_and_relevance_pages(self):
        seen = []
        with patch.object(discover, '_items', lambda url: seen.append(url) or []), \
             patch.object(discover, '_resolve', lambda *a, **k: ([], 0)), \
             patch.object(discover, '_store', lambda *a, **k: 0):
            discover.youtube_long_form(['gta 6'])
        self.assertTrue(any('sp=' + discover.SP_DATE_WEEK in url for url in seen))
        self.assertTrue(any('sp=' not in url for url in seen))

    def test_long_form_walks_the_hit_channel_back_catalogue(self):
        calls = []
        tile = {'id': 'aaaaaaaaaaa', 'title': 't', 'views': 10, 'age_hours': 5,
                'duration': 600, 'channel': '/@creator', 'is_short': False, 'live': False}

        def fake(url):
            calls.append(url)
            return [tile] if 'search_query' in url else []

        with patch.object(discover, '_items', fake), \
             patch.object(discover, '_resolve', lambda *a, **k: ([], 0)), \
             patch.object(discover, '_store', lambda *a, **k: 0):
            discover.youtube_long_form(['gta 6'])
        self.assertIn('https://www.youtube.com/@creator/videos', calls)


class XTimeline(unittest.TestCase):
    def capture(self, tweets, handles=('creator',)):
        kept = []
        with patch.object(discover, '_syndication_tweets', lambda handle: tweets), \
             patch.object(discover, '_store',
                          lambda rows, *a, **k: kept.extend(rows) or len(rows)):
            discover.x_status([], list(handles))
        return kept

    def tweet(self, status_id, hours_ago, media='video'):
        from email.utils import formatdate
        import time as clock
        return {'id_str': status_id,
                'full_text': 'GTA 6 clip',
                'created_at': formatdate(clock.time() - hours_ago * 3600, usegmt=True),
                'extended_entities': {'media': [{'type': media}]},
                'user': {'screen_name': 'creator'}}

    def test_status_id_author_and_timestamp_are_recorded(self):
        kept = self.capture([self.tweet('2123417684985495637', 6)])
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]['fields']['status_id'], '2123417684985495637')
        self.assertEqual(kept[0]['fields']['author'], 'creator')
        self.assertTrue(kept[0]['fields']['timestamp'])
        self.assertEqual(kept[0]['url'],
                         'https://x.com/creator/status/2123417684985495637')

    def test_non_video_and_out_of_window_posts_are_skipped(self):
        kept = self.capture([self.tweet('2123417684985495600', 6, media='photo'),
                             self.tweet('2123417684985495601', 40)])
        self.assertEqual(kept, [])

    def test_snowflake_fallback_supplies_a_real_time(self):
        from email.utils import formatdate
        import time as clock
        stamp = clock.time() - 5 * 3600
        status_id = str(int((stamp * 1000 - 1288834974657)) << 22)
        kept = self.capture([{'id_str': status_id, 'full_text': 'clip',
                              'extended_entities': {'media': [{'type': 'video'}]},
                              'user': {'screen_name': 'creator'}}])
        self.assertEqual(len(kept), 1)
        self.assertTrue(kept[0]['fields']['timestamp'])

    def test_no_handle_and_no_link_is_blocked_not_checked(self):
        with patch.object(discover.source_coverage, 'record') as record:
            self.assertEqual(discover.x_status([], []), 0)
        self.assertEqual(record.call_args[0][2], 'blocked')
        self.assertIn('login', record.call_args[1]['error'])


if __name__ == '__main__':
    unittest.main()
