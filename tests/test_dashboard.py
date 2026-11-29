"""Dashboard reads the same state the pipeline writes; it never invents it."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
import dashboard


class Snapshot(unittest.TestCase):
    def test_snapshot_covers_formats_pools_episodes_failures_and_release(self):
        value = dashboard.snapshot()
        for key in ('accounts', 'release', 'formats', 'categories', 'gates',
                    'games', 'ledger', 'pipeline', 'pools', 'episodes',
                    'clips', 'failures', 'recurring_failures'):
            self.assertIn(key, value)
        ids = {row['id'] for row in value['formats']}
        self.assertIn('gaming-explainer', ids)
        self.assertIn('gaming-standalone', ids)
        self.assertIn('gap_minutes', value['release'])
        listicle = next(row for row in value['formats'] if row['id'] == 'gaming-listicle')
        self.assertIn('lesson_gate', listicle['required_gates'])
        self.assertIn('trigger', value['gates']['lesson']['fields'])
        self.assertGreaterEqual(value['ledger']['counts']['enforced'], 1)

    def test_html_is_read_only_and_names_the_accounts(self):
        html = dashboard.render_html(dashboard.snapshot())
        self.assertIn('Content production dashboard', html)
        self.assertIn('Formats', html)
        self.assertIn('Rule ledger', html)
        self.assertIn('Release queue', html)
        self.assertNotIn('<form', html)


if __name__ == '__main__':
    unittest.main()
