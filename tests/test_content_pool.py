"""Shared candidate pool and multi-format batch planning.

These tests pin the speed-up contract: one research pass, three distinct lanes,
no padding, no reused events, and no qualification without the facts the build
gates already require.
"""
import hashlib
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
import content_pool
from top5_engine import read, write


def _iso(hours_ago):
    return (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()


def _card(index, *, score=24, hours_ago=6, event_key=None, story=True,
          lesson=True, event_type='crash', status='qualified'):
    story_block = ({'claim': 'it looked safe', 'setup': 'he hit the ramp',
                    'turn': 'the truck flipped', 'consequence': 'it landed on a car'}
                   if story else {})
    lesson_block = ({'kind': 'mechanic', 'learned': 'you can launch a truck off a ramp',
                     'how': 'hit the ramp at full speed', 'result': 'the truck lands on a car'}
                    if lesson else {})
    return {
        'id': f'card{index:02d}',
        'url': f'https://www.twitch.tv/creator/clip/Event{index}',
        'platform': 'twitch',
        'category': 'gaming',
        'creator': f'creator{index}',
        'title': f'event {index}',
        'published_at': _iso(hours_ago),
        'duration': 30.0,
        'width': 1920,
        'height': 1080,
        'sha256': hashlib.sha256(f'event{index}'.encode()).hexdigest(),
        'file': f'C:/media/event{index}.mp4',
        'status': status,
        'tags': [event_type],
        'event': {'type': event_type, 'onset': 'approach',
                  'action': 'hit', 'consequence': 'flipped onto a car'},
        'event_key': event_key or f'event-{index}',
        'story': story_block,
        'lesson': lesson_block,
        'face_camera': False,
        'face_crop': None,
        'payoff_window': [4.0, 7.0],
        'cuts': [[0.0, 30.0]],
        'editorial_score': score,
        'traction': {'views': 5000 - index},
        'inspection': f'evidence/card{index:02d}',
        'rejection': '',
        'notes': '',
        'source_ready': True,
        'source_missing': [],
        'provenance': {'type': 'original_stream', 'evidence': 'channel VOD'},
        'game_verification': {'status': 'verified', 'game': 'GTA6',
                              'evidence': 'GTA 6 HUD and characters visible'},
        'content_type': 'gameplay',
        'streamer': False,
        'reuse_basis': {'type': 'reference_creator', 'reference': 'house style'},
        'added_at': _iso(0),
        'updated_at': _iso(0),
    }


class PoolCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / '.render-temp')
        self.pools = Path(self.temp.name) / 'pools'
        self.pools.mkdir()
        self._patch = patch.object(content_pool, 'POOLS', self.pools)
        self._patch.start()
        self.addCleanup(self._patch.stop)
        self.addCleanup(self.temp.cleanup)

    def make(self, ident='batch', cards=None, request='test batch', category='gaming'):
        content_pool.new_pool(ident, request, category=category)
        p = self.pools / ident
        if cards is not None:
            pool = read(p / 'pool.json')
            pool['candidates'] = cards
            content_pool._save(p, pool)
        return p


class NewPoolTest(PoolCase):
    def test_new_pool_is_idempotent(self):
        first = content_pool.new_pool('batch', 'make three videos')
        second = content_pool.new_pool('batch', 'a different request')
        self.assertEqual(first, second)
        pool = read(Path(first) / 'pool.json')
        self.assertEqual(pool['request'], 'make three videos')
        self.assertEqual(pool['window_hours'], [3.0, 24.0])
        self.assertTrue(pool['enforce_window'])

    def test_unknown_category_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'Unknown category'):
            content_pool.new_pool('podcasts', 'nope', category='podcasts')

    def test_planned_category_collects_but_plan_explains_the_block(self):
        p = self.make('news', cards=[], request='news update', category='news')
        self.assertEqual(content_pool.status(p)['category'], 'news')
        result = content_pool.plan(p)
        self.assertEqual(result['ready'], 0)
        self.assertIn('No active format', result['detail'])

    def test_invalid_pool_id_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'Invalid pool ID'):
            content_pool.new_pool('../escape', 'bad')


class PlanTest(PoolCase):
    def test_one_pool_supports_all_four_active_lanes(self):
        cards = [_card(i, score=30 - i / 10, hours_ago=4 + i / 100) for i in range(24)]
        p = self.make(cards=cards)
        result = content_pool.plan(p)
        lanes = {row['format']: row for row in result['plans']}
        self.assertEqual(set(lanes), {'gaming-top5', 'gaming-listicle',
                                      'gaming-standalone', 'gaming-explainer'})
        for row in result['plans']:
            self.assertEqual(row['status'], 'ready', row)
        ids = [cid for row in result['plans'] for cid in row['candidates']]
        events = [key for row in result['plans'] for key in row['events']]
        self.assertEqual(len(ids), len(set(ids)), 'candidate reused across lanes')
        self.assertEqual(len(events), len(set(events)), 'event reused across lanes')

    def test_four_events_do_not_pad_a_top5(self):
        p = self.make(cards=[_card(i) for i in range(4)])
        result = content_pool.plan(p)
        lanes = {row['format']: row for row in result['plans']}
        self.assertEqual(lanes['gaming-top5']['status'], 'blocked')
        self.assertIn('insufficient supply', lanes['gaming-top5']['reason'])
        self.assertEqual(lanes['gaming-top5']['candidates'], [])
        self.assertEqual(lanes['gaming-standalone']['status'], 'ready')

    def test_duplicate_events_cannot_fill_a_lane(self):
        cards = [_card(i, event_key='same-moment') for i in range(5)]
        p = self.make(cards=cards)
        result = content_pool.plan(p, outputs=['top5'])
        self.assertEqual(result['plans'][0]['status'], 'blocked')
        self.assertEqual(result['plans'][0]['candidates'], [])
        self.assertEqual(result['plans'][0]['partial'], ['card00'])

    def test_stale_candidates_are_excluded_by_default(self):
        # Outside the pool's 3-24 h window at the moment they were added.
        cards = [_card(i, hours_ago=30) for i in range(5)]
        p = self.make(cards=cards)
        self.assertEqual(content_pool.plan(p, outputs=['top5'])['plans'][0]['status'],
                         'blocked')
        self.assertEqual(content_pool.plan(p, outputs=['top5'],
                                           include_stale=True)['plans'][0]['status'],
                         'ready')

    def test_a_source_inside_the_window_when_found_survives_a_slow_review(self):
        # 12 h old when it was discovered 20 h ago, so 32 h old at build time.
        # The find was honest; the review just took a day.
        card = _card(0)
        card['published_at'] = _iso(32)
        card['discovered_at'] = _iso(20)
        card['added_at'] = _iso(20)
        p = self.make(cards=[card])
        pool = read(p / 'pool.json')
        self.assertTrue(content_pool._inside_window(
            pool, card, datetime.now(timezone.utc)))

    def test_an_old_finding_does_not_stay_fresh_forever(self):
        # Inside the window at discovery, but 120 h of review is not a delay,
        # it is a stale lead and must be re-discovered.
        card = _card(0)
        card['published_at'] = _iso(130)
        card['discovered_at'] = _iso(120)
        card['added_at'] = _iso(120)
        p = self.make(cards=[card])
        pool = read(p / 'pool.json')
        self.assertFalse(content_pool._inside_window(
            pool, card, datetime.now(timezone.utc)))

    def test_listicle_needs_micro_stories(self):
        cards = [_card(i, story=False) for i in range(8)]
        p = self.make(cards=cards)
        result = content_pool.plan(p, outputs=['listicle'])
        self.assertEqual(result['plans'][0]['status'], 'blocked')
        self.assertIn('micro-story', result['plans'][0]['reason'])

    def test_listicle_needs_a_transferable_lesson(self):
        cards = [_card(i, lesson=False) for i in range(8)]
        p = self.make(cards=cards)
        result = content_pool.plan(p, outputs=['listicle'])
        self.assertEqual(result['plans'][0]['status'], 'blocked')
        self.assertIn('transferable lesson', result['plans'][0]['reason'])

    def test_listicle_rejects_an_unknown_lesson_kind(self):
        cards = [_card(i) for i in range(8)]
        for card in cards:
            card['lesson'] = {**card['lesson'], 'kind': 'vibes'}
        p = self.make(cards=cards)
        result = content_pool.plan(p, outputs=['listicle'])
        self.assertEqual(result['plans'][0]['status'], 'blocked')
        self.assertIn('lesson kind', result['plans'][0]['reason'])

    def test_published_history_is_never_replanned(self):
        cards = [_card(i) for i in range(5)]
        p = self.make(cards=cards)
        fake = {'episodes': [{'moments': [{'event_key': 'event-0'}],
                              'sources': []}]}
        with patch.object(content_pool, 'history', return_value=fake):
            result = content_pool.plan(p, outputs=['top5'])
        self.assertEqual(result['plans'][0]['status'], 'blocked')
        self.assertNotIn('card00', result['plans'][0]['candidates'])

    def test_rejected_cards_are_not_supply(self):
        cards = [_card(i) for i in range(5)]
        cards[0]['status'] = 'rejected'
        p = self.make(cards=cards)
        result = content_pool.plan(p, outputs=['top5'])
        self.assertEqual(result['plans'][0]['status'], 'blocked')

    def test_status_reports_coverage_without_writing_a_plan(self):
        p = self.make(cards=[_card(i) for i in range(5)])
        state = content_pool.status(p)
        lanes = {row['format']: row for row in state['lanes']}
        self.assertEqual(lanes['gaming-top5']['supply'], 5)
        self.assertEqual(lanes['gaming-listicle']['supply'], 5)
        self.assertEqual(lanes['gaming-standalone']['supply'], 5)
        self.assertTrue((p / 'progress.json').is_file())

    def test_handoff_names_the_exact_files_and_leaves_gates_authoritative(self):
        p = self.make(cards=[_card(i) for i in range(5)])
        content_pool.plan(p, outputs=['top5'])
        result = content_pool.handoff_plan(p)
        manifest = read(Path(result['manifest']))
        self.assertEqual(len(manifest['candidates']), 5)
        self.assertIn('validate', manifest['next'])
        self.assertTrue(Path(result['handoff']).is_file())
        self.assertIn('POOL PLAN HANDOFF', Path(result['handoff']).read_text(encoding='utf-8'))

    def test_handoff_refuses_an_unready_plan(self):
        p = self.make(cards=[_card(i) for i in range(3)])
        content_pool.plan(p, outputs=['top5'])
        with self.assertRaisesRegex(ValueError, 'no ready plan'):
            content_pool.handoff_plan(p)


class VerifyAndTagTest(PoolCase):
    def make_fetched(self):
        p = self.make(cards=[])
        pool = read(p / 'pool.json')
        card = _card(0, status='fetched')
        card.update({'face_camera': None, 'cuts': None, 'payoff_window': None,
                     'editorial_score': None, 'event': {}, 'story': {},
                     'source_ready': False, 'source_missing': [
                         'primary-capture provenance', 'frame-level GTA 6 verification',
                         'content type (gameplay/official/fan_made/generated)',
                         'whether the source is a streamer capture',
                         'editorial reuse basis']})
        (p / 'sources' / card['id']).mkdir(parents=True)
        write(p / 'sources' / card['id'] / 'source.json', {
            'id': card['id'], 'url': card['url'], 'platform': 'twitch',
            'creator': 'creator0', 'file': card['file'], 'sha256': card['sha256'],
            'duration': 30.0, 'width': 1920, 'height': 1080, 'has_audio': True,
            'published_at': card['published_at'],
            'provenance': {'type': 'unknown', 'evidence': ''},
            'game_verification': {'status': 'unverified', 'game': '', 'evidence': ''},
            'reuse_basis': {'type': 'unknown', 'reference': ''},
            'content_type': 'unverified',
        })
        pool['candidates'] = [card]
        content_pool._save(p, pool)
        return p, card

    def test_qualifying_without_verified_source_is_refused(self):
        p, _ = self.make_fetched()
        with self.assertRaisesRegex(ValueError, 'unverified source'):
            content_pool.tag(p, 'card00', 'crash', consequence='flipped',
                             payoff=[4, 7], cuts=[[0, 12]], score=24,
                             status='qualified')

    def test_verify_records_the_facts_the_build_gates_need(self):
        p, _ = self.make_fetched()
        result = content_pool.verify(
            p, 'card00', provenance_type='original_stream',
            provenance_evidence='streamer channel VOD',
            game_evidence='GTA 6 HUD and characters', content_type='gameplay',
            streamer=False, reuse_basis='reference_creator',
            reuse_reference='house style', face_camera=False)
        self.assertTrue(result['source_ready'])
        source = read(p / 'sources' / 'card00' / 'source.json')
        self.assertEqual(source['game_verification']['status'], 'verified')
        self.assertFalse(source['face_camera'])
        card = next(c for c in read(p / 'pool.json')['candidates']
                    if c['id'] == 'card00')
        self.assertTrue(card['source_ready'])
        self.assertEqual(card['content_type'], 'gameplay')

    def test_tag_qualifies_only_with_event_payoff_score_and_framing(self):
        p, _ = self.make_fetched()
        content_pool.verify(p, 'card00', provenance_type='original_stream',
                            provenance_evidence='VOD', game_evidence='HUD',
                            content_type='gameplay', streamer=False,
                            reuse_basis='reference_creator',
                            reuse_reference='house style', face_camera=False)
        card = content_pool.tag(p, 'card00', 'crash', consequence='flipped',
                                payoff=[4, 7], cuts=[[0, 12]], score=24,
                                status='qualified', tags=['crash', 'flip'])
        self.assertEqual(card['status'], 'qualified')
        self.assertEqual(card['payoff_window'], [4.0, 7.0])
        self.assertEqual(card['tags'], ['crash', 'flip'])
        self.assertEqual(read(p / 'pool.json')['candidates'][0]['status'], 'qualified')

    def test_rejection_needs_a_reason(self):
        p, _ = self.make_fetched()
        with self.assertRaisesRegex(ValueError, 'why the event was rejected'):
            content_pool.tag(p, 'card00', status='rejected')

    def test_facecam_crop_must_stay_inside_the_frame(self):
        p, _ = self.make_fetched()
        with self.assertRaisesRegex(ValueError, 'outside the source frame'):
            content_pool.verify(p, 'card00', provenance_type='original_stream',
                                provenance_evidence='VOD', game_evidence='HUD',
                                content_type='gameplay', streamer=True,
                                reuse_basis='reference_creator',
                                reuse_reference='house', face_camera=True,
                                face_crop=[1900, 0, 400, 300])


class FetchTest(PoolCase):
    def test_parallel_fetch_dedupes_one_source_per_url(self):
        def fake(action, url, folder=None, start=None, end=None):
            if action == 'metadata':
                return {'id': 'abc', 'title': 'clip', 'timestamp': 1795311436,
                        'duration': 30, 'view_count': 1234, 'uploader': 'someone'}
            target = Path(folder) / 'source-av.mp4'
            target.write_bytes(b'a real file placeholder')
            return {'file': str(target), 'width': 1920, 'height': 1080,
                    'duration': 30.0, 'has_audio': True}
        p = self.make(cards=[])
        rows = [{'url': 'https://www.twitch.tv/x/clip/One', 'platform': 'twitch'},
                {'url': 'https://www.twitch.tv/x/clip/One/', 'platform': 'twitch'},
                {'url': 'https://www.twitch.tv/x/clip/Two', 'platform': 'twitch'}]
        with patch('media_tools.bounded', side_effect=fake):
            result = content_pool.fetch_many(p, rows, workers=3)
        self.assertEqual(result['requested'], 2)
        self.assertEqual(result['downloaded'], 2)
        pool = read(p / 'pool.json')
        self.assertEqual(len(pool['candidates']), 2)
        self.assertTrue(all(c['status'] == 'fetched' for c in pool['candidates']))

    def test_compilation_titles_are_refused_before_download(self):
        def fake(action, url, folder=None):
            if action == 'metadata':
                return {'title': 'GTA 6 BEST MOMENTS #4', 'timestamp': 1795311436,
                        'duration': 30, 'uploader': 'compiler'}
            raise AssertionError('must not download a compilation')
        p = self.make(cards=[])
        with patch('media_tools.bounded', side_effect=fake):
            result = content_pool.fetch_many(
                p, [{'url': 'https://www.youtube.com/watch?v=abcdefghijk',
                     'platform': 'youtube'}], workers=1)
        self.assertEqual(result['downloaded'], 0)
        self.assertIn('compilation', result['errors'][0]['error'])
        self.assertEqual(read(p / 'pool.json')['candidates'], [])

    def test_a_multi_hour_stream_is_never_downloaded_whole(self):
        # The old gap: acquisition could only grab whole files, so 6-14 hour
        # streams were silently left out of the pool.
        def fake(action, url, folder=None, start=None, end=None):
            if action == 'metadata':
                return {'title': 'GTA 6 day 5', 'timestamp': 1795311436,
                        'duration': 8 * 3600, 'uploader': 'streamer'}
            raise AssertionError('must not download an eight-hour VOD whole')
        p = self.make(cards=[])
        with patch('media_tools.bounded', side_effect=fake):
            result = content_pool.fetch_many(
                p, [{'url': 'https://www.twitch.tv/videos/1234567890',
                     'platform': 'twitch'}], workers=1)
        self.assertEqual(result['downloaded'], 0)
        self.assertIn('--section', result['errors'][0]['error'])

    def test_the_same_stream_can_supply_two_distinct_windows(self):
        def fake(action, url, folder=None, start=None, end=None):
            if action == 'metadata':
                return {'title': 'GTA 6 day 5', 'timestamp': 1795311436,
                        'duration': 8 * 3600, 'uploader': 'streamer'}
            self.assertIsNotNone(start)
            target = Path(folder) / 'source-av.mp4'
            target.write_bytes(f'{start}-{end}'.encode())
            return {'file': str(target), 'width': 1920, 'height': 1080,
                    'duration': float(end) - float(start), 'has_audio': True}
        p = self.make(cards=[])
        rows = [{'url': 'https://www.twitch.tv/videos/1234567890',
                 'platform': 'twitch', 'start': 600, 'end': 780},
                {'url': 'https://www.twitch.tv/videos/1234567890',
                 'platform': 'twitch', 'start': 7200, 'end': 7380}]
        with patch('media_tools.bounded', side_effect=fake):
            result = content_pool.fetch_many(p, rows, workers=2)
        self.assertEqual(result['downloaded'], 2)
        cards = read(p / 'pool.json')['candidates']
        self.assertEqual(len({c['id'] for c in cards}), 2)
        self.assertEqual([c['section'] for c in sorted(cards, key=lambda c: c['section']['start'])],
                         [{'start': 600.0, 'end': 780.0},
                          {'start': 7200.0, 'end': 7380.0}])

    def test_acquisition_audit_flags_a_method_with_findings_but_no_media(self):
        def fake(action, url, folder=None, start=None, end=None):
            if action == 'metadata':
                return {'title': 'clip', 'timestamp': 1795311436,
                        'duration': 30, 'uploader': 'someone'}
            target = Path(folder) / 'source-av.mp4'
            target.write_bytes(b'placeholder')
            return {'file': str(target), 'width': 1920, 'height': 1080,
                    'duration': 30.0, 'has_audio': True}
        p = self.make(cards=[])
        with patch('media_tools.bounded', side_effect=fake):
            content_pool.fetch_many(
                p, [{'url': 'https://www.twitch.tv/x/clip/One',
                     'platform': 'twitch'}], workers=1)
        finding = {'id': 'f1', 'platform': 'twitch', 'method': 'vod_list',
                   'url': 'https://www.twitch.tv/videos/999', 'note': ''}
        with patch('discovery.distinct', return_value=[finding]):
            rows = content_pool.acquisition_audit(read(p / 'pool.json'))
        row = next(r for r in rows if r['method'] == 'twitch/vod_list')
        self.assertEqual(row['state'], 'never_acquired')
        self.assertEqual(row['findings'], 1)


if __name__ == '__main__':
    unittest.main()
