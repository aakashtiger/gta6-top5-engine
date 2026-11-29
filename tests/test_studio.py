import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'studio'))

import analytics
import catalog
import jobs
import library
import paths

# `app/studio.py` is a Tk module with the same name as the package. Put the repo
# root ahead of app/ so `studio.api` resolves to the package, not that file.
sys.path.insert(0, str(ROOT))
sys.modules.pop('studio', None)
import studio.api as api
from fastapi.testclient import TestClient


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding='utf-8')
    return path


class TempCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.jobs_file = self.base / 'jobs.json'

    def tearDown(self):
        self.tmp.cleanup()


class JobValidationTest(TempCase):
    def create(self, **payload):
        return jobs.create(payload, path=self.jobs_file)

    def assertRejected(self, message, **payload):
        with self.assertRaises(ValueError) as caught:
            self.create(**payload)
        self.assertIn(message, str(caught.exception))

    def test_default_job_is_queued_with_no_episodes(self):
        job = self.create()
        self.assertEqual(job['status'], 'queued')
        self.assertEqual(job['format'], 'gaming-top5')
        self.assertEqual(job['category'], 'gaming')
        self.assertEqual(job['count'], 1)
        self.assertEqual(job['cadence_minutes'], 120)
        self.assertEqual(job['episodes'], [])
        self.assertEqual(jobs.progress(job), {'created': 0, 'planned': 1, 'percent': 0})

    def test_count_zero_rejected(self):
        self.assertRejected('between 1 and 10', count=0)

    def test_count_eleven_rejected(self):
        self.assertRejected('between 1 and 10', count=11)

    def test_count_not_a_number_rejected(self):
        self.assertRejected('whole number', count='many')

    def test_count_float_string_rejected(self):
        self.assertRejected('whole number', count='2.5')

    def test_unknown_format_rejected(self):
        self.assertRejected('Unknown format', format='podcast')

    def test_unknown_topic_rejected(self):
        self.assertRejected('Unknown topic', topic='underwater basket weaving')

    def test_cadence_below_minimum_rejected(self):
        self.assertRejected('30-1440', cadence_minutes=29)

    def test_cadence_above_maximum_rejected(self):
        self.assertRejected('30-1440', cadence_minutes=1441)

    def test_cadence_not_a_number_rejected(self):
        self.assertRejected('whole number', cadence_minutes='soon')

    def test_note_over_500_rejected(self):
        self.assertRejected('500', note='x' * 501)

    def test_note_at_500_allowed(self):
        self.assertEqual(len(self.create(note='x' * 500)['note']), 500)

    def test_listicle_uses_five_things_theme_only(self):
        self.assertRejected('five-things', format='listicle', topic='swimming')

    def test_listicle_with_random_allowed(self):
        job = self.create(format='listicle', topic='random')
        self.assertEqual(job['format'], 'gaming-listicle')
        self.assertEqual(job['content_type'], 'five_things')

    def test_planned_category_rejected_with_reason(self):
        with self.assertRaises(ValueError) as caught:
            self.create(format='news-update', topic='game-news')
        message = str(caught.exception)
        self.assertIn('planned format', message)
        self.assertIn('adapter', message)

    def test_garden_hacks_is_active_now(self):
        job = self.create(format='garden-hacks', topic='garden-hacks')
        self.assertEqual(job['category'], 'garden')

    def test_a_planned_format_is_rejected_until_its_engine_exists(self):
        self.assertRejected('planned format', format='kitchen-how-to', topic='cooking-methods')

    def test_aliases_resolve_to_real_theme_ids(self):
        self.assertEqual(catalog.resolve_topic('car crash'), 'vehicle-crash')
        self.assertEqual(catalog.resolve_topic('aeroplane crash'), 'plane-crash')
        self.assertEqual(catalog.resolve_topic('NPCs'), 'npc-roasts')
        self.assertEqual(catalog.resolve_topic('surprise me'), 'random')

    def test_blank_and_unknown_topics_rejected(self):
        with self.assertRaises(ValueError):
            catalog.resolve_topic('   ')
        with self.assertRaises(ValueError):
            catalog.resolve_topic('definitely not a theme')

    def test_job_ids_are_unique(self):
        first = self.create()
        second = self.create()
        self.assertNotEqual(first['id'], second['id'])

    def test_jobs_persist_across_loads(self):
        created = self.create(count=3)
        self.assertEqual([row['id'] for row in jobs.jobs(self.jobs_file)], [created['id']])

    def test_missing_job_file_reads_as_empty(self):
        self.assertEqual(jobs.load(self.base / 'nothing.json')['jobs'], [])


class JobLifecycleTest(TempCase):
    def create(self, **payload):
        return jobs.create(payload, path=self.jobs_file)

    def test_attach_moves_to_producing_then_done(self):
        job = self.create(count=2)
        job = jobs.attach_episode(job['id'], 'ep-a', path=self.jobs_file)
        self.assertEqual(job['status'], 'producing')
        self.assertEqual(jobs.progress(job)['percent'], 50)
        job = jobs.attach_episode(job['id'], 'ep-b', path=self.jobs_file)
        self.assertEqual(job['status'], 'done')
        self.assertEqual(jobs.progress(job)['percent'], 100)

    def test_duplicate_episode_rejected(self):
        job = self.create(count=2)
        jobs.attach_episode(job['id'], 'ep-a', path=self.jobs_file)
        with self.assertRaises(ValueError) as caught:
            jobs.attach_episode(job['id'], 'ep-a', path=self.jobs_file)
        self.assertIn('already attached', str(caught.exception))

    def test_attach_beyond_plan_rejected(self):
        job = self.create(count=1)
        jobs.attach_episode(job['id'], 'ep-a', path=self.jobs_file)
        with self.assertRaises(ValueError) as caught:
            jobs.attach_episode(job['id'], 'ep-b', path=self.jobs_file)
        self.assertIn('planned', str(caught.exception))

    def test_blank_episode_rejected(self):
        job = self.create()
        with self.assertRaises(ValueError) as caught:
            jobs.attach_episode(job['id'], '   ', path=self.jobs_file)
        self.assertIn('required', str(caught.exception))

    def test_attach_to_cancelled_rejected(self):
        job = self.create()
        jobs.cancel(job['id'], path=self.jobs_file)
        with self.assertRaises(ValueError) as caught:
            jobs.attach_episode(job['id'], 'ep-a', path=self.jobs_file)
        self.assertIn('cancelled', str(caught.exception))

    def test_cancel_twice_rejected(self):
        job = self.create()
        jobs.cancel(job['id'], path=self.jobs_file)
        with self.assertRaises(ValueError):
            jobs.cancel(job['id'], path=self.jobs_file)

    def test_cancel_unknown_job_rejected(self):
        with self.assertRaises(ValueError):
            jobs.cancel('job-nope', path=self.jobs_file)

    def test_unknown_status_rejected(self):
        job = self.create()
        with self.assertRaises(ValueError):
            jobs.update(job['id'], path=self.jobs_file, status='teleported')

    def test_summary_ignores_cancelled_plans(self):
        keep = self.create(count=2)
        drop = self.create(count=5)
        jobs.cancel(drop['id'], path=self.jobs_file)
        jobs.attach_episode(keep['id'], 'ep-a', path=self.jobs_file)
        summary = jobs.summary(self.jobs_file)
        self.assertEqual(summary['jobs'], 2)
        self.assertEqual(summary['planned_videos'], 2)
        self.assertEqual(summary['created_videos'], 1)
        self.assertEqual(summary['by_status']['cancelled'], 1)


class CatalogTest(unittest.TestCase):
    def test_formats_are_listed(self):
        ids = {row['id'] for row in catalog.formats()}
        self.assertEqual(ids, {
            'gaming-top5', 'gaming-listicle', 'gaming-standalone', 'gaming-explainer',
            'kitchen-finds', 'kitchen-how-to', 'baby-five-things', 'baby-gear',
            'sports-top5', 'sports-moment', 'fitness-five-things', 'garden-hacks',
            'news-update'})

    def test_every_format_but_the_two_planned_ones_is_active(self):
        active = {row['id'] for row in catalog.formats() if row['available']}
        self.assertEqual(active, {
            'gaming-top5', 'gaming-listicle', 'gaming-standalone', 'gaming-explainer',
            'kitchen-finds', 'baby-five-things', 'baby-gear',
            'sports-top5', 'sports-moment', 'fitness-five-things', 'garden-hacks'})
        planned = {row['id'] for row in catalog.formats() if not row['available']}
        self.assertEqual(planned, {'kitchen-how-to', 'news-update'})

    def test_categories_carry_formats_and_topics(self):
        rows = {row['id']: row for row in catalog.categories()}
        self.assertTrue(rows['gaming']['available'])
        self.assertTrue(rows['kitchen']['available'])
        self.assertFalse(rows['news']['available'])
        self.assertEqual({fmt['id'] for fmt in rows['gaming']['formats']},
                         {'gaming-top5', 'gaming-listicle', 'gaming-standalone',
                          'gaming-explainer'})
        self.assertTrue(any(topic['id'] == 'kitchen-finds' for topic in rows['kitchen']['topics']))
        self.assertEqual(rows['kitchen']['topics'][-1]['id'], 'random')

    def test_topics_resolve_per_category(self):
        self.assertEqual(catalog.resolve_topic('kitchen finds', category='kitchen'), 'kitchen-finds')
        self.assertEqual(catalog.resolve_topic('random', category='garden'), 'random')
        with self.assertRaises(ValueError):
            catalog.resolve_topic('vehicle crash', category='kitchen')

    def test_settings_expose_new_crash_topics(self):
        ids = {row['id'] for row in catalog.themes()}
        for expected in ('vehicle-crash', 'bike-crash', 'plane-crash', 'swimming',
                         'police-chases', 'explosions', 'ragdolls', 'realism', 'npc-roasts'):
            self.assertIn(expected, ids)

    def test_topics_include_random_last(self):
        rows = catalog.topics()
        self.assertEqual(rows[-1]['id'], 'random')

    def test_unknown_format_message_lists_choices(self):
        with self.assertRaises(ValueError) as caught:
            catalog.format_for('short')
        self.assertIn('top5', str(caught.exception))

    def test_pick_theme_avoids_recent(self):
        recent = [theme['id'] for theme in catalog.themes()][:-1]
        self.assertNotIn(catalog.pick_theme(recent=recent), recent)


class LibraryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.top5 = Path(self.tmp.name) / 'top5'
        self.clips = Path(self.tmp.name) / 'clips'
        self.top5.mkdir()
        self.clips.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def episode(self, run, receipt=None, state=None, duration=None, export=False):
        folder = self.top5 / run
        write(folder / 'episode.json', {'id': run, 'title': 'T ' + run, 'theme': 'crazy',
                                        'content_type': 'top5',
                                        'created_at': '2026-11-20T10:00:00+00:00'})
        if receipt is not None:
            write(folder / 'publication-receipt.json', receipt)
        if state is not None:
            write(folder / 'state.json', state)
        if duration is not None:
            write(folder / 'project' / 'edit-plan.json', {'duration': duration})
        if export:
            target = folder / 'project' / 'short.mp4'
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'x')
        return folder

    def test_empty_library(self):
        self.assertEqual(library.top5_videos(self.top5), [])
        self.assertEqual(library.clip_videos(self.clips), [])

    def test_partial_receipt_is_part_published(self):
        self.episode('one', receipt={'youtube': {'status': 'published', 'url': 'https://youtu.be/x',
                                                 'verified_at': '2026-11-20T11:00:00+00:00',
                                                 'export_sha256': 'abc'}})
        row = library.top5_videos(self.top5)[0]
        self.assertEqual(row['status'], 'part_published')
        self.assertEqual(row['published_at'], '2026-11-20T11:00:00+00:00')
        self.assertEqual(row['export_sha256'], 'abc')
        self.assertFalse(row['has_export'])

    def test_full_receipt_is_published(self):
        self.episode('two', receipt={
            'youtube': {'status': 'published', 'url': 'https://youtube.com/shorts/x'},
            'instagram': {'status': 'published', 'url': 'https://instagram.com/reel/y'},
        })
        row = library.top5_videos(self.top5)[0]
        self.assertEqual(row['status'], 'published')
        self.assertEqual(set(row['platforms']), {'youtube', 'instagram'})

    def test_published_without_url_is_not_counted(self):
        self.episode('three', receipt={'youtube': {'status': 'published'}})
        row = library.top5_videos(self.top5)[0]
        self.assertEqual(row['platforms'], {})
        self.assertEqual(row['status'], 'unknown')

    def test_duration_and_export_are_read_from_project(self):
        self.episode('four', duration=61.25, export=True, state={'export_sha256': 'deadbeef'})
        row = library.top5_videos(self.top5)[0]
        self.assertEqual(row['duration_seconds'], 61.25)
        self.assertTrue(row['has_export'])
        self.assertEqual(row['export_sha256'], 'deadbeef')

    def test_malformed_episode_json_is_skipped_not_guessed(self):
        (self.top5 / 'broken').mkdir()
        (self.top5 / 'broken' / 'episode.json').write_text('{not json', encoding='utf-8')
        self.assertEqual(library.top5_videos(self.top5), [])

    def test_clip_batch_lists_each_clip(self):
        batch = self.clips / 'batch-one'
        write(batch / 'batch.json', {'mode': 'single_clip_batch', 'theme': 'gun-npc',
                                     'created_at': '2026-11-21T09:00:00+00:00',
                                     'clips': [{'id': 'c-one', 'title': 'Clip One'}]})
        write(batch / 'videos' / 'c-one' / 'publication-receipt.json',
              {'youtube': {'status': 'published', 'url': 'https://youtube.com/shorts/z'}})
        rows = library.clip_videos(self.clips)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['kind'], 'standalone')
        self.assertEqual(rows[0]['status'], 'part_published')

    def test_listicle_kind_is_recorded(self):
        folder = self.top5 / 'list'
        write(folder / 'episode.json', {'id': 'list', 'content_type': 'five_things'})
        self.assertEqual(library.top5_videos(self.top5)[0]['kind'], 'listicle')

    def test_category_and_format_default_to_gaming(self):
        self.episode('cat-default')
        row = library.top5_videos(self.top5)[0]
        self.assertEqual(row['category'], 'gaming')
        self.assertEqual(row['format'], 'gaming-top5')

    def test_explicit_category_is_preserved(self):
        folder = self.top5 / 'kitchen-one'
        write(folder / 'episode.json', {'id': 'kitchen-one', 'title': 'K',
                                        'content_type': 'product_finds',
                                        'category': 'kitchen', 'format': 'kitchen-finds'})
        row = library.top5_videos(self.top5)[0]
        self.assertEqual(row['category'], 'kitchen')
        self.assertEqual(row['format'], 'kitchen-finds')

    def test_category_counts_split_by_category(self):
        self.episode('g-one')
        folder = self.top5 / 'k-one'
        write(folder / 'episode.json', {'id': 'k-one', 'title': 'K',
                                        'content_type': 'product_finds',
                                        'category': 'kitchen', 'format': 'kitchen-finds'})
        counts = library.category_counts(library.top5_videos(self.top5))
        self.assertEqual(counts['gaming']['total'], 1)
        self.assertEqual(counts['gaming']['label'], 'Gaming')
        self.assertEqual(counts['kitchen']['total'], 1)

    def test_videos_sort_newest_first_and_find_works(self):
        self.episode('old', receipt={'youtube': {'status': 'published',
                                                 'url': 'https://youtu.be/o',
                                                 'verified_at': '2026-11-01T00:00:00+00:00'}})
        self.episode('new', receipt={'instagram': {'status': 'published',
                                                   'url': 'https://instagram.com/reel/n',
                                                   'verified_at': '2026-11-22T00:00:00+00:00'}})
        with mock.patch.object(library.paths, 'TOP5', self.top5), \
                mock.patch.object(library.paths, 'CLIPS', self.clips):
            rows = library.videos()
            self.assertEqual([row['id'] for row in rows], ['new', 'old'])
            self.assertIsNotNone(library.find('new'))
            self.assertIsNone(library.find('missing'))

    def test_counts_split_published_and_unpublished(self):
        rows = [{'status': 'published'}, {'status': 'part_published'},
                {'status': 'unknown'}, {'status': 'ready'}]
        self.assertEqual(library.counts(rows),
                         {'total': 4, 'published': 1, 'part_published': 1, 'unpublished': 2})

    def test_bad_timestamp_becomes_null(self):
        self.episode('bad-time', receipt={'youtube': {'status': 'published',
                                                      'url': 'https://youtu.be/b',
                                                      'verified_at': 'not-a-date'}})
        self.assertIsNone(library.top5_videos(self.top5)[0]['published_at'])


class AnalyticsTest(unittest.TestCase):
    def test_post_keys(self):
        self.assertEqual(analytics.post_key('youtube', 'https://www.youtube.com/shorts/abc123'),
                         'youtube:abc123')
        self.assertEqual(analytics.post_key('instagram', 'https://www.instagram.com/reel/XYZ/'),
                         'instagram:XYZ')
        self.assertIsNone(analytics.post_key('youtube', 'https://example.com/v'))
        self.assertIsNone(analytics.post_key('youtube', None))

    def test_no_samples_reports_absence(self):
        report = analytics.summary([])
        self.assertEqual(report, {'samples': 0, 'latest': None, 'growth': None, 'hours': None})

    def test_one_sample_is_a_snapshot_not_growth(self):
        report = analytics.summary([{'observed_at': '2026-11-22T10:00:00+00:00',
                                     'views': 40, 'likes': 2, 'comments': 1}])
        self.assertEqual(report['samples'], 1)
        self.assertEqual(report['latest']['views'], 40)
        self.assertIsNone(report['growth'])

    def test_two_samples_compute_growth_and_rate(self):
        report = analytics.summary([
            {'observed_at': '2026-11-22T12:00:00+00:00', 'views': 100, 'likes': 5, 'comments': 1},
            {'observed_at': '2026-11-22T08:00:00+00:00', 'views': 40, 'likes': 2, 'comments': 0},
        ])
        self.assertEqual(report['samples'], 2)
        self.assertEqual(report['latest']['views'], 100)
        self.assertEqual(report['growth']['views'], 60)
        self.assertEqual(report['growth']['likes'], 3)
        self.assertEqual(report['hours'], 4.0)
        self.assertEqual(report['growth']['views_per_hour'], 15.0)

    def test_identical_timestamps_do_not_divide_by_zero(self):
        report = analytics.summary([
            {'observed_at': '2026-11-22T12:00:00+00:00', 'views': 10},
            {'observed_at': '2026-11-22T12:00:00+00:00', 'views': 20},
        ])
        self.assertIsNone(report['hours'])
        self.assertIsNone(report['growth']['views_per_hour'])

    def test_non_dict_samples_ignored(self):
        report = analytics.summary(['nope', None, {'observed_at': '2026-11-22T12:00:00+00:00',
                                                   'views': 7}])
        self.assertEqual(report['samples'], 1)

    def test_enrich_marks_unmeasured_and_totals_measured(self):
        rows = [
            {'id': 'a', 'kind': 'top5', 'platforms': {
                'youtube': {'url': 'https://youtube.com/shorts/a'}}},
            {'id': 'b', 'kind': 'top5', 'platforms': {
                'instagram': {'url': 'https://instagram.com/reel/b'}}},
            {'id': 'c', 'kind': 'top5', 'platforms': {}},
        ]
        samples = {'youtube:a': [{'observed_at': '2026-11-22T10:00:00+00:00', 'views': 11}],
                   'instagram:b': [{'observed_at': '2026-11-22T10:00:00+00:00', 'views': 4}]}
        out = analytics.enrich(rows, samples)
        self.assertEqual(out[0]['measured_views'], 11)
        self.assertEqual(out[1]['measured_views'], 4)
        self.assertIsNone(out[2]['measured_views'])

    def test_overview_without_posts_states_no_claim(self):
        data = analytics.overview([], samples={})
        self.assertIsNone(data['totals'])
        self.assertIn('No published post', data['notes'][0])

    def test_overview_best_worst_and_format_buckets(self):
        rows = [
            {'id': 'a', 'kind': 'top5', 'title': 'A', 'platforms': {
                'youtube': {'url': 'https://youtube.com/shorts/a'}}},
            {'id': 'b', 'kind': 'top5', 'title': 'B', 'platforms': {
                'youtube': {'url': 'https://youtube.com/shorts/b'}}},
        ]
        samples = {'youtube:a': [{'observed_at': '2026-11-22T10:00:00+00:00', 'views': 50}],
                   'youtube:b': [{'observed_at': '2026-11-22T10:00:00+00:00', 'views': 5}]}
        data = analytics.overview(rows, samples)
        self.assertEqual(data['best']['id'], 'a')
        self.assertEqual(data['worst']['id'], 'b')
        self.assertEqual(data['by_format']['top5']['measured'], 2)
        self.assertEqual(data['totals']['views'], 55)

    def test_format_bucket_notes_partial_sampling(self):
        rows = [{'id': str(i), 'kind': 'listicle', 'title': str(i), 'platforms': {}} for i in range(2)]
        rows[0]['platforms'] = {'youtube': {'url': 'https://youtube.com/shorts/a'}}
        samples = {'youtube:a': [{'observed_at': '2026-11-22T10:00:00+00:00', 'views': 1}]}
        data = analytics.overview(rows, samples)
        self.assertTrue(any('listicle' in note for note in data['notes']))

    def test_findings_report_best_and_low_sample_count(self):
        rows = [{'id': 'a', 'kind': 'top5', 'title': 'A', 'platforms': {
            'youtube': {'url': 'https://youtube.com/shorts/a'}}},
            {'id': 'b', 'kind': 'top5', 'title': 'B', 'platforms': {
                'instagram': {'url': 'https://instagram.com/reel/b'}}}]
        samples = {'youtube:a': [{'observed_at': '2026-11-22T10:00:00+00:00', 'views': 9}]}
        data = analytics.findings(rows, samples)
        self.assertTrue(any('A' in line for line in data['went_well']))
        self.assertTrue(any('Only 1 of 2' in line for line in data['did_not']))


class WorkerHealthTest(unittest.TestCase):
    def test_missing_heartbeat_is_stopped(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(paths, 'WORKER_STATUS', Path(tmp) / 'nope.json'):
                health = api.worker_health()
        self.assertFalse(health['running'])
        self.assertIn('not running', health['reason'])

    def test_fresh_heartbeat_is_running(self):
        now = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            target = write(Path(tmp) / 'status.json', {
                'pid': 42, 'heartbeat_at': (now - timedelta(seconds=30)).isoformat()})
            with mock.patch.object(paths, 'WORKER_STATUS', target):
                health = api.worker_health(now)
        self.assertTrue(health['running'])
        self.assertEqual(health['pid'], 42)

    def test_stale_heartbeat_is_stopped(self):
        now = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            target = write(Path(tmp) / 'status.json', {
                'pid': 42, 'heartbeat_at': (now - timedelta(minutes=9)).isoformat()})
            with mock.patch.object(paths, 'WORKER_STATUS', target):
                health = api.worker_health(now)
        self.assertFalse(health['running'])
        self.assertIn('five minutes', health['reason'])


class ApiTest(TempCase):
    def setUp(self):
        super().setUp()
        self.top5 = self.base / 'top5'
        self.clips = self.base / 'clips'
        self.top5.mkdir()
        self.clips.mkdir()
        self.patches = [
            mock.patch.object(paths, 'JOBS', self.jobs_file),
            mock.patch.object(paths, 'TOP5', self.top5),
            mock.patch.object(paths, 'CLIPS', self.clips),
            mock.patch.object(paths, 'WORKER_STATUS', self.base / 'worker.json'),
        ]
        for patch in self.patches:
            patch.start()
        self.slot = datetime(2026, 11, 22, 16, 0, tzinfo=timezone.utc)
        self.slot_patches = [
            mock.patch.object(api.publish_schedule, 'next_slot', lambda at=None: self.slot),
            mock.patch.object(api.publish_schedule, 'entries', lambda: []),
            mock.patch.object(api.publish_schedule, 'gap_minutes', lambda: 120),
        ]
        for patch in self.slot_patches:
            patch.start()
        self.client = TestClient(api.create_app())

    def tearDown(self):
        for patch in reversed(self.slot_patches):
            patch.stop()
        for patch in reversed(self.patches):
            patch.stop()
        super().tearDown()

    def test_overview_shape_with_empty_disk(self):
        body = self.client.get('/api/overview').json()
        self.assertEqual(body['cadence_minutes'], 120)
        self.assertEqual(body['videos']['total'], 0)
        self.assertFalse(body['worker']['running'])
        self.assertEqual(body['next_slot'], '2026-11-22T16:00:00+00:00')

    def test_catalog_limits_count_to_ten(self):
        body = self.client.get('/api/catalog').json()
        self.assertEqual(body['max_count'], 10)
        self.assertTrue(any(row['id'] == 'vehicle-crash' for row in body['topics']))
        self.assertTrue(any(row['id'] == 'gaming' for row in body['categories']))
        kitchen = next(row for row in body['categories'] if row['id'] == 'kitchen')
        self.assertTrue(kitchen['available'])
        self.assertTrue(any(topic['id'] == 'kitchen-finds' for topic in kitchen['topics']))
        news = next(row for row in body['categories'] if row['id'] == 'news')
        self.assertFalse(news['available'])

    def test_system_exposes_categories_formats_gates_ledger_and_games(self):
        body = self.client.get('/api/system').json()
        self.assertTrue(any(row['id'] == 'gaming' for row in body['categories']))
        fmt = next(row for row in body['formats'] if row['id'] == 'gaming-listicle')
        self.assertIn('lesson_gate', fmt['required_gates'])
        self.assertIn('lesson', body['gates'])
        self.assertIn('trigger', body['gates']['lesson']['fields'])
        self.assertGreaterEqual(body['ledger']['counts']['enforced'], 1)
        self.assertTrue(any(row['id'] == 'GTA6' for row in body['games']))
        self.assertGreaterEqual(body['summary']['active_formats'], 1)

    def test_create_job_stores_category(self):
        res = self.client.post('/api/jobs', json={'format': 'gaming-listicle', 'topic': 'random'})
        self.assertEqual(res.status_code, 200)
        job = res.json()['job']
        self.assertEqual(job['category'], 'gaming')
        self.assertEqual(job['content_type'], 'five_things')

    def test_create_job_for_planned_format_is_400(self):
        res = self.client.post('/api/jobs', json={'format': 'news-update', 'topic': 'game-news'})
        self.assertEqual(res.status_code, 400)
        self.assertIn('planned format', res.json()['detail'])

    def test_create_job_and_list_progress(self):
        res = self.client.post('/api/jobs', json={'format': 'top5', 'topic': 'car crash',
                                                  'count': 2, 'cadence_minutes': 120})
        self.assertEqual(res.status_code, 200)
        job = res.json()['job']
        self.assertEqual(job['topic'], 'vehicle-crash')
        listed = self.client.get('/api/jobs').json()
        self.assertEqual(listed['summary']['planned_videos'], 2)
        self.assertEqual(listed['jobs'][0]['progress']['percent'], 0)

    def test_create_job_with_bad_count_is_400(self):
        res = self.client.post('/api/jobs', json={'count': 11})
        self.assertEqual(res.status_code, 400)
        self.assertIn('1 and 10', res.json()['detail'])

    def test_create_job_with_bad_topic_is_400(self):
        res = self.client.post('/api/jobs', json={'topic': 'nonsense'})
        self.assertEqual(res.status_code, 400)

    def test_cancel_job_route(self):
        job = self.client.post('/api/jobs', json={'count': 1}).json()['job']
        res = self.client.post(f"/api/jobs/{job['id']}/cancel")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['job']['status'], 'cancelled')
        self.assertEqual(self.client.post(f"/api/jobs/{job['id']}/cancel").status_code, 400)

    def test_plan_unknown_video_is_404(self):
        self.assertEqual(self.client.get('/api/schedule/plan/nope').status_code, 404)

    def test_plan_refuses_already_published_video(self):
        with mock.patch.object(api.library, 'find', return_value={
                'id': 'x', 'kind': 'top5', 'has_export': True,
                'platforms': {'youtube': {'url': 'https://youtu.be/x'}}}):
            res = self.client.get('/api/schedule/plan/x')
        self.assertEqual(res.status_code, 409)
        self.assertIn('duplicate', res.json()['detail'])

    def test_plan_refuses_video_without_export(self):
        with mock.patch.object(api.library, 'find', return_value={
                'id': 'x', 'kind': 'top5', 'has_export': False, 'platforms': {}}):
            self.assertEqual(self.client.get('/api/schedule/plan/x').status_code, 409)

    def test_plan_returns_slot_and_confirm_token(self):
        with mock.patch.object(api.library, 'find', return_value={
                'id': 'x', 'kind': 'top5', 'has_export': True, 'platforms': {}}):
            plan = self.client.get('/api/schedule/plan/x').json()
        self.assertEqual(plan['slot'], '2026-11-22T16:00:00+00:00')
        self.assertEqual(plan['confirm_token'], 'SCHEDULE')
        self.assertEqual(plan['cadence_minutes'], 120)

    def test_queue_requires_literal_confirm_token(self):
        with mock.patch.object(api.library, 'find', return_value={
                'id': 'x', 'kind': 'top5', 'has_export': True, 'platforms': {}}):
            res = self.client.post('/api/schedule/queue/x', json={'confirm': 'schedule'})
            missing = self.client.post('/api/schedule/queue/x', json={})
        self.assertEqual(res.status_code, 400)
        self.assertIn('SCHEDULE', res.json()['detail'])
        self.assertEqual(missing.status_code, 400)

    def test_queue_never_shells_out_without_confirm(self):
        with mock.patch.object(api.library, 'find', return_value={
                'id': 'x', 'kind': 'top5', 'has_export': True, 'platforms': {}}), \
                mock.patch.object(api.subprocess, 'run') as runner:
            self.client.post('/api/schedule/queue/x', json={'confirm': 'no'})
        runner.assert_not_called()

    def test_analytics_with_no_data_is_explicit(self):
        body = self.client.get('/api/analytics').json()
        self.assertIsNone(body['overview']['totals'])
        self.assertTrue(body['notes'])
        self.assertTrue(any(row['id'] == 'hold_at_3s' for row in body['metrics']))

    def test_index_and_static_are_served(self):
        index = self.client.get('/')
        self.assertEqual(index.status_code, 200)
        self.assertIn('Content Studio', index.text)
        self.assertEqual(self.client.get('/static/app.js').status_code, 200)

    def test_confirm_token_constant(self):
        self.assertEqual(api.CONFIRM, 'SCHEDULE')


if __name__ == '__main__':
    unittest.main()
