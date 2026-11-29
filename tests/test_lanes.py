"""Every opened lane stays visible until it is finished, parked or retired."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import lanes


class LaneTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        for name in ('top5', 'clips'):
            (self.root / 'outputs' / name).mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def lane(self, kind, ident, status, parked=None, at=None):
        path = self.root / 'outputs' / kind / ident
        path.mkdir(parents=True)
        state = {'status': status, 'detail': 'Next real action',
                 'updated_at': (at or datetime.now(timezone.utc)).isoformat()}
        if parked:
            state['parked'] = {'reason': parked, 'at': (at or datetime.now(timezone.utc)).isoformat()}
        (path / 'state.json').write_text(json.dumps(state), encoding='utf-8')
        return path

    def test_terminal_lanes_do_not_hold_the_slot(self):
        self.lane('top5', 'old-episode', 'published')
        self.lane('clips', 'old-batch', 'scheduled')
        self.lane('top5', 'retired-episode', 'retired')
        self.assertEqual(lanes.open_lanes(self.root), [])
        self.assertEqual(lanes.audit(self.root)['violations'], [])

    def test_two_open_lanes_are_a_violation_and_activation_refuses(self):
        self.lane('top5', 'listicle', 'needs_sources')
        newer = self.lane('top5', 'explainer', 'prepared')
        report = lanes.audit(self.root)
        self.assertEqual(len(report['open']), 2)
        self.assertTrue(any('More than one lane is open' in row for row in report['violations']))
        with self.assertRaises(ValueError):
            lanes.activate(newer)

    def test_parking_requires_a_reason_and_keeps_the_lane_visible(self):
        path = self.lane('top5', 'listicle', 'needs_sources')
        with self.assertRaises(ValueError):
            lanes.park(path, 'later')
        lanes.park(path, 'finish after the explainer ships')
        report = lanes.audit(self.root)
        self.assertEqual(report['open'], [])
        self.assertEqual(report['parked'][0]['id'], 'listicle')
        self.assertTrue(any('Parked lane: listicle' in line for line in report['lines']))

    def test_resume_clears_parking_only_when_no_other_lane_is_open(self):
        first = self.lane('top5', 'listicle', 'needs_sources')
        second = self.lane('top5', 'explainer', 'prepared')
        lanes.park(first, 'wait for the explainer')
        with self.assertRaises(ValueError):
            lanes.resume(first)
        lanes.park(second, 'wait for the listicle')
        lanes.resume(first)
        self.assertEqual([row['id'] for row in lanes.open_lanes(self.root)], ['listicle'])
        self.assertEqual([row['id'] for row in lanes.parked_lanes(self.root)], ['explainer'])

    def test_a_parked_lane_older_than_the_limit_is_flagged(self):
        old = datetime.now(timezone.utc) - timedelta(hours=30)
        self.lane('clips', 'forgotten-batch', 'in_progress', 'waiting for sources', at=old)
        report = lanes.audit(self.root, max_parked_hours=24)
        self.assertTrue(any('over the 24h limit' in row for row in report['violations']))

    def test_retiring_a_batch_moves_it_out_of_the_queue(self):
        path = self.lane('clips', 'blocked-batch', 'in_progress')
        result = lanes.retire(path, 'clip was blocked at build and never recovered')
        self.assertEqual(result['kind'], 'batch')
        self.assertFalse(path.exists())
        moved = self.root / 'outputs' / 'retired' / 'blocked-batch'
        self.assertTrue((moved / 'state.json').is_file())
        self.assertEqual(json.loads((moved / 'state.json').read_text(encoding='utf-8'))['status'], 'retired')
        self.assertEqual(lanes.open_lanes(self.root), [])


if __name__ == '__main__':
    unittest.main()
