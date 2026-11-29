"""Review copies and the review queue.

These tests run on a generated file, not on a network source: the contract is
"a 5 fps silent proxy, the audio, a transcript attempt, and an honest receipt",
and that is checkable without YouTube.
"""
import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / 'app'))
import scan

FFMPEG = ROOT / 'runtime-bin' / 'ffmpeg.exe'
FFPROBE = ROOT / 'runtime-bin' / 'ffprobe.exe'


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def probe(path):
    result = subprocess.run([str(FFPROBE), '-v', 'error', '-show_streams',
                             '-show_format', '-of', 'json', str(path)],
                            capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def make_clip(folder, seconds=6):
    target = Path(folder) / 'source.mp4'
    subprocess.run([str(FFMPEG), '-y', '-v', 'error',
                    '-f', 'lavfi', '-i', f'testsrc2=size=640x360:rate=30:duration={seconds}',
                    '-f', 'lavfi', '-i', f'sine=frequency=440:duration={seconds}',
                    '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
                    '-c:a', 'aac', '-shortest', str(target)], check=True)
    return target


class ReviewCopyTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / '.render-temp')
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.clip = make_clip(self.folder, seconds=6)

    def test_proxy_is_five_fps_and_carries_no_audio(self):
        out = self.folder / 'proxy.mp4'
        scan.proxy_video(self.clip, out)
        data = probe(out)
        kinds = [row['codec_type'] for row in data['streams']]
        self.assertEqual(kinds, ['video'])
        rate = data['streams'][0]['r_frame_rate']
        self.assertEqual(rate, '5/1')

    def test_audio_is_kept_out_of_the_proxy(self):
        out = self.folder / 'audio.m4a'
        scan.audio_track(self.clip, out)
        kinds = [row['codec_type'] for row in probe(out)['streams']]
        self.assertEqual(kinds, ['audio'])

    def test_receipt_proves_full_coverage_even_without_a_transcript(self):
        receipt = scan.one('local://clip', platform='twitch', local=self.clip,
                           folder=self.folder / 'scan', asr=False)
        self.assertEqual(receipt['state'], 'ready')
        review = receipt['review']
        self.assertEqual(review['fps'], 5)
        self.assertEqual(review['coverage'], 1.0)
        self.assertAlmostEqual(review['reviewed_seconds'], 6.0, delta=1.0)
        self.assertEqual(review['transcript_source'], 'skipped')
        self.assertTrue(Path(review['proxy']).is_file())
        self.assertTrue(Path(review['audio']).is_file())
        self.assertTrue((self.folder / 'scan' / 'scan.json').is_file())

    def test_change_track_is_a_hint_not_a_verdict(self):
        proxy = self.folder / 'proxy.mp4'
        scan.proxy_video(self.clip, proxy)
        delta = scan.delta_track(proxy)
        self.assertEqual(len(delta), 29)
        self.assertTrue(all(0.0 <= value <= 1.0 for value in delta))
        rows = scan.hints(delta)
        self.assertTrue(rows)
        self.assertEqual([row['at'] for row in rows], sorted(row['at'] for row in rows))
        self.assertLessEqual(len(rows), 8)

    def test_a_long_source_says_why_there_is_no_transcript(self):
        result = scan.transcript(str(self.folder / 'missing.m4a'), 6 * 3600)
        self.assertEqual(result['source'], 'unavailable')
        self.assertIn('ASR is bounded', result['reason'])

    def test_each_asr_chunk_is_offset_to_its_source_position(self):
        """Chunk 2 is minute 5, not a second copy of the opening."""
        calls = []

        def fake(path, seconds=180, start=0.0):
            calls.append(start)
            return [{'start': start + 0.5, 'end': start + 1.0, 'text': 'x'}]

        with patch('speech_evidence.transcribe', fake):
            result = scan.transcript('/review-audio.m4a', seconds=650)
        self.assertEqual(calls, [0, 300, 600])
        self.assertEqual([row['start'] for row in result['segments']],
                         [0.5, 300.5, 600.5])

    def test_audio_chunk_seeks_before_reading(self):
        import speech_evidence
        args = speech_evidence._audio_args('x.m4a', 30, start=600)
        self.assertIn('-ss', args)
        self.assertEqual(args[args.index('-ss') + 1], '600.0')
        self.assertLess(args.index('-ss'), args.index('-i'))

    def test_rate_limited_captions_do_not_cost_the_review_copy(self):
        """Labels are optional: a caption 429 must not abort the whole download."""
        folder = self.folder / 'fetch'
        target = folder / 'review-copy.mp4'

        class FakeYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def extract_info(self, url, download=True):
                if self.opts.get('skip_download'):
                    raise RuntimeError('HTTP Error 429: Too Many Requests')
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b'not a real video')
                return {'ext': 'mp4'}

            def prepare_filename(self, info):
                return str(target)

        subs = []
        with patch('yt_dlp.YoutubeDL', FakeYDL):
            media, height = scan._fetch('https://example.com/v', folder, 600, subs)
        self.assertEqual(Path(media), target)
        self.assertEqual(height, scan.PROXY_SMALL_HEIGHT)
        self.assertEqual(subs, [])


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / '.render-temp')
        self.addCleanup(self.temp.cleanup)
        self.queue = Path(self.temp.name) / 'review-queue.json'
        self._patch = patch.object(scan, 'QUEUE', self.queue)
        self._patch.start()
        self.addCleanup(self._patch.stop)

    def rows(self, method, ages):
        """Findings discovered now, published `age` hours before that."""
        now = datetime.now(timezone.utc)
        return [{'id': f'{method}-{age}', 'platform': method.split('/')[0],
                 'method': method.split('/')[1],
                 'url': f'https://example.com/{method}/{age}',
                 'at': now.isoformat(),
                 'publish_date': (now - timedelta(hours=age)).strftime('%Y-%m-%dT%H:%M:%S'),
                 'title': f'{age} hours old at discovery'} for age in ages]

    def discovered_at(self, method, age, waited):
        """A finding published `age` h before it was discovered, `waited` h ago."""
        now = datetime.now(timezone.utc)
        found = now - timedelta(hours=waited)
        return [{'id': f'{method}-{age}-{waited}', 'platform': method.split('/')[0],
                 'method': method.split('/')[1],
                 'url': f'https://example.com/{method}/{age}-{waited}',
                 'at': found.isoformat(),
                 'publish_date': (found - timedelta(hours=age)).strftime('%Y-%m-%dT%H:%M:%S'),
                 'title': 'published before it was found'}]

    def test_only_in_window_leads_are_fresh_and_newest_comes_first(self):
        with patch.object(scan, 'findings', return_value=self.rows('twitch/vod_list',
                                                                   [5, 10, 40])):
            state = scan.build()
        rows = state['fresh']['twitch/vod_list']
        self.assertEqual([row['found_age_hours'] for row in rows], [5.0, 10.0])
        self.assertEqual(state['aged']['twitch/vod_list'], 1)

    def test_freshness_is_judged_when_the_lead_was_found(self):
        # 8 h old at discovery, found 30 h ago: 38 h old now, still reviewable.
        with patch.object(scan, 'findings',
                          return_value=self.discovered_at('twitch/clip_pages', 8, 30)):
            state = scan.build()
        rows = state['fresh']['twitch/clip_pages']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['found_age_hours'], 8.0)
        self.assertEqual(rows[0]['waited_hours'], 30.0)

    def test_a_lead_past_the_review_grace_is_expired(self):
        with patch.object(scan, 'findings',
                          return_value=self.discovered_at('twitch/clip_pages', 8, 60)):
            state = scan.build()
        self.assertNotIn('twitch/clip_pages', state['fresh'])
        self.assertEqual(state['aged']['twitch/clip_pages'], 1)

    def test_the_next_video_is_taken_only_after_the_previous_one_fails(self):
        with patch.object(scan, 'findings', return_value=self.rows('twitch/vod_list',
                                                                   [5, 10])):
            state = scan.build()
            first = scan.take('twitch/vod_list', state)
            self.assertEqual(first['found_age_hours'], 5.0)
            scan.advance('twitch/vod_list', first['url'], 'nothing', 'no turn')
            second = scan.take('twitch/vod_list')
        self.assertEqual(second['found_age_hours'], 10.0)

    def test_a_verdict_is_kept_across_a_rebuild(self):
        with patch.object(scan, 'findings', return_value=self.rows('twitch/clip_pages',
                                                                   [6])):
            state = scan.build()
        row = scan.take('twitch/clip_pages', state)
        scan.advance('twitch/clip_pages', row['url'], 'nothing', 'no consequence')
        with patch.object(scan, 'findings', return_value=self.rows('twitch/clip_pages',
                                                                   [6])):
            scan.build()
            # The take must be resolved against the same findings; outside this
            # patch it would read the live ledger and could legitimately fall
            # back to a real undated Twitch clip.
            self.assertEqual(scan.take('twitch/clip_pages'), None)

    def test_an_undated_finding_is_never_queued_as_fresh(self):
        rows = [{'platform': 'youtube', 'method': 'long_form',
                 'url': 'https://example.com/undated', 'publish_date': '',
                 'title': 'no date'}]
        with patch.object(scan, 'findings', return_value=rows):
            state = scan.build()
        self.assertEqual(state['fresh'].get('youtube/long_form') or [], [])
        self.assertEqual(state['undated']['youtube/long_form'], 1)

    def test_bad_outcome_is_refused(self):
        with self.assertRaises(ValueError):
            scan.advance('twitch/vod_list', 'https://example.com/x', 'maybe')


if __name__ == '__main__':
    unittest.main()
