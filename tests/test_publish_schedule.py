import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

import publish_schedule


class ScheduleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Path(self.tmp.name) / 'schedule.json'
        self.original_ledger = publish_schedule.LEDGER
        self.original_publications = publish_schedule.last_publications
        publish_schedule.LEDGER = self.ledger
        publish_schedule.last_publications = lambda: []
        self.base = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)

    def tearDown(self):
        publish_schedule.LEDGER = self.original_ledger
        publish_schedule.last_publications = self.original_publications
        self.tmp.cleanup()

    def test_next_slot_waits_two_hours_after_the_last_post(self):
        self.assertEqual(publish_schedule.next_slot(self.base), self.base + timedelta(minutes=10))
        publish_schedule.last_publications = lambda: [self.base]
        self.assertEqual(publish_schedule.next_slot(self.base + timedelta(minutes=30)),
                         self.base + timedelta(hours=2))

    def test_slot_inside_the_gap_is_refused(self):
        publish_schedule.last_publications = lambda: [self.base]
        row = {'id': 'x', 'run_at': publish_schedule.iso(self.base + timedelta(minutes=60)),
               'platform': 'instagram', 'target': {'episode': 'e1'}, 'status': 'queued'}
        with self.assertRaisesRegex(ValueError, 'gap'):
            publish_schedule.validate(row)

    def test_same_target_cannot_queue_twice_on_one_platform(self):
        slot = publish_schedule.iso(self.base + timedelta(hours=2))
        row = {'id': 'one', 'run_at': slot, 'platform': 'instagram',
               'target': {'episode': 'e1'}, 'status': 'queued'}
        publish_schedule.add_many([row])
        again = {**row, 'id': 'two'}
        with self.assertRaisesRegex(ValueError, 'already scheduled'):
            publish_schedule.add_many([again])
        youtube = {**row, 'id': 'three', 'platform': 'youtube'}
        publish_schedule.add_many([youtube])
        self.assertEqual(len(publish_schedule.entries()), 2)

    def test_due_only_returns_arrived_instagram_slots(self):
        early = {'id': 'a', 'run_at': publish_schedule.iso(self.base - timedelta(minutes=5)),
                 'platform': 'instagram', 'target': {'episode': 'e1'}, 'status': 'queued'}
        later = {'id': 'b', 'run_at': publish_schedule.iso(self.base + timedelta(minutes=30)),
                 'platform': 'instagram', 'target': {'episode': 'e2'}, 'status': 'queued'}
        youtube = {'id': 'c', 'run_at': publish_schedule.iso(self.base - timedelta(minutes=5)),
                   'platform': 'youtube', 'target': {'episode': 'e1'}, 'status': 'scheduled'}
        publish_schedule.add_many([early, later, youtube])
        self.assertEqual([row['id'] for row in publish_schedule.due(self.base)], ['a'])

    def test_mark_records_the_real_result(self):
        row = {'id': 'a', 'run_at': publish_schedule.iso(self.base),
               'platform': 'instagram', 'target': {'episode': 'e1'}, 'status': 'queued'}
        publish_schedule.add_many([row])
        publish_schedule.mark('a', status='published', url='https://www.instagram.com/reel/X/')
        row = publish_schedule.entries()[0]
        self.assertEqual(row['status'], 'published')
        self.assertEqual(row['url'], 'https://www.instagram.com/reel/X/')
        self.assertIn('updated_at', row)

    def test_release_moment_uses_the_saved_platform_time(self):
        evidence = Path(self.tmp.name) / 'confirmation.json'
        evidence.write_text(json.dumps({'publish_at': None,
                                        'published_at': '2026-11-27T21:39:23Z'}),
                            encoding='utf-8')
        value = {'verified_at': '2026-11-27T22:38:48+00:00', 'evidence': str(evidence)}
        self.assertEqual(publish_schedule.release_moment(value),
                         datetime(2026, 11, 27, 21, 39, 23, tzinfo=timezone.utc))

    def test_receipt_published_at_beats_the_verified_time(self):
        value = {'verified_at': '2026-11-27T22:38:48+00:00',
                 'published_at': '2026-11-27T21:39:23+00:00'}
        self.assertEqual(publish_schedule.release_moment(value),
                         datetime(2026, 11, 27, 21, 39, 23, tzinfo=timezone.utc))

    def test_settings_own_the_gap(self):
        self.assertEqual(publish_schedule.gap_minutes(), 120)

    def test_release_moment_prefers_the_scheduled_publish_time(self):
        evidence = Path(self.tmp.name) / 'youtube-upload-response.json'
        evidence.write_text(json.dumps({'scheduled_for': '2026-11-22T19:20:00+00:00'}),
                            encoding='utf-8')
        value = {'status': 'published', 'verified_at': '2026-11-22T19:05:52+00:00',
                 'evidence': str(evidence)}
        self.assertEqual(publish_schedule.release_moment(value),
                         datetime(2026, 11, 22, 19, 20, tzinfo=timezone.utc))

    def test_release_moment_uses_the_receipt_stamp_when_it_has_one(self):
        value = {'status': 'published', 'verified_at': '2026-11-22T19:05:52+00:00',
                 'publish_at': '2026-11-22T21:20:00+00:00'}
        self.assertEqual(publish_schedule.release_moment(value),
                         datetime(2026, 11, 22, 21, 20, tzinfo=timezone.utc))

    def test_release_moment_without_a_schedule_falls_back_to_verification(self):
        value = {'status': 'published', 'verified_at': '2026-11-22T19:05:52+00:00'}
        self.assertEqual(publish_schedule.release_moment(value),
                         datetime(2026, 11, 22, 19, 5, 52, tzinfo=timezone.utc))

    def test_a_slot_is_not_blocked_by_the_upload_it_just_made(self):
        publish_schedule.last_publications = lambda: [self.base]
        row = {'id': 'x', 'run_at': publish_schedule.iso(self.base), 'platform': 'youtube',
               'target': {'batch': 'b', 'clip': 'c'}, 'status': 'scheduled'}
        publish_schedule.validate(row)
        self.assertEqual(publish_schedule.next_slot(self.base),
                         self.base + timedelta(hours=2))


if __name__ == '__main__':
    unittest.main()
