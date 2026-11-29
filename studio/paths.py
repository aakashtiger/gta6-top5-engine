"""Shared paths and small file helpers for the Studio app.

Studio is a local control room over the existing production pipeline. It adds no
new renderer and no new publisher: it reads the same manifests, receipts and
schedules the CLI writes, and it queues work through the same commands.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'app'
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

DATA = ROOT / 'data'
TOP5 = ROOT / 'outputs' / 'top5'
CLIPS = ROOT / 'outputs' / 'clips'
SETTINGS = ROOT / 'top5' / 'settings.json'
JOBS = DATA / 'studio-jobs.json'
WORKER_STATUS = DATA / 'publish-worker.status.json'
PERFORMANCE = DATA / 'social-performance.json'


def read_json(path, default=None):
    """Read JSON, returning `default` for a missing or unreadable file."""
    path = Path(path)
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding='utf-8')


def settings():
    return read_json(SETTINGS, {}) or {}
