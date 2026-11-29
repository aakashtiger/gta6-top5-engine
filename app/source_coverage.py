"""Per-platform, per-method discovery coverage, taken from the source table.

A supply shortfall is only evidence once every method in the table has actually
run. An unchecked method is not an empty source, and a check that found nothing
has to say what it looked at — otherwise a broken parser, a lazily loaded page or
a login wall is reported as a shortage of footage.

The ledger is append-only; the latest row per (platform, method) is current.
`require_complete` is the gate that stops "the sources are exhausted" from being
claimed on partial coverage.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from workspace import ROOT

LEDGER = ROOT / 'data' / 'source-coverage.json'
STATUSES = ('checked', 'blocked')

# The source table, one row per distinct method. `must_record` is what a real
# finding has to carry; a "|" separates accepted alternatives. `gotcha` is the
# reason a check can look successful while proving nothing, so it is stored with
# the row and shown whenever the method is reported.
REQUIRED = (
    {'platform': 'twitch', 'method': 'live',
     'label': 'Twitch live: directory by game, then channel hop',
     'must_record': ['stream_id', 'channel', 'utc_start', 'capture_time'],
     'gotcha': 'VOD expires; capture within 24 h'},
    {'platform': 'twitch', 'method': 'vod_list',
     'label': 'Twitch VOD: channel VOD list',
     'must_record': ['vod_id', 'offset'],
     'gotcha': 'VOD expires; record the offset while the VOD is still up'},
    {'platform': 'twitch', 'method': 'clip_pages',
     'label': 'Twitch clips: clip pages',
     'must_record': ['clip_slug', 'offset'],
     'gotcha': 'clips are already edited - run the overlay check'},
    {'platform': 'youtube', 'method': 'live',
     'label': 'YouTube live: Live filter, then Recently ended',
     'must_record': ['video_id', 'start_time', 'live_flag'],
     'gotcha': 'live chat overlay must not be in frame'},
    {'platform': 'youtube', 'method': 'long_form',
     'label': 'YouTube long-form: search + channel back-catalogue',
     'must_record': ['video_id', 'publish_date', 'duration'],
     'gotcha': 'compilations hide in funny moments titles'},
    {'platform': 'youtube', 'method': 'shorts',
     'label': 'YouTube Shorts: channel shorts tab, search',
     'must_record': ['video_id', 'views', 'date'],
     'gotcha': 'most carry captions or logos - reject'},
    {'platform': 'reddit', 'method': 'post_links',
     'label': 'Reddit: subreddit hot/top, direct post links',
     'must_record': ['post_id', 'author', 'timestamp'],
     'gotcha': 'needs OAuth or an export; 403 without it'},
    {'platform': 'x', 'method': 'status_links',
     'label': 'X: direct status links, or the public embed timeline per account',
     'must_record': ['status_id', 'author', 'timestamp'],
     'gotcha': 'video often lower bitrate; search needs login'},
)
KEYS = {(row['platform'], row['method']): row for row in REQUIRED}


def label_of(platform, method):
    row = KEYS.get((platform, method))
    return row['label'] if row else f'{platform}/{method}'


def must_record(platform, method):
    row = KEYS.get((platform, method))
    return list(row['must_record']) if row else []


def _now():
    return datetime.now(timezone.utc).isoformat()


def _path(root=None):
    return (Path(root) / 'data' / 'source-coverage.json') if root else LEDGER


def read(root=None):
    path = _path(root)
    if not path.is_file():
        return {'version': 1, 'rows': []}
    return json.loads(path.read_text(encoding='utf-8'))


def record(platform, method, status, *, count=0, detail='', url='', error='',
           at=None, root=None):
    """Record one real check. A zero result must say what was looked at."""
    key = (str(platform), str(method))
    if key not in KEYS:
        raise ValueError('Unknown source method: ' + '/'.join(key))
    status = str(status)
    if status not in STATUSES:
        raise ValueError('Coverage status must be checked or blocked')
    detail = str(detail or '').strip()
    error = str(error or '').strip()
    if status == 'blocked' and not error:
        raise ValueError('A blocked source needs the real error, not a label')
    count = int(count or 0)
    if status == 'checked' and count == 0 and not detail:
        raise ValueError('A zero-result check must record what it actually scanned')
    spec = KEYS[key]
    row = {'at': at or _now(), 'platform': key[0], 'method': key[1],
           'label': spec['label'], 'status': status, 'count': count,
           'detail': detail, 'url': str(url or ''), 'error': error,
           'gotcha': spec['gotcha'], 'must_record': spec['must_record']}
    path = _path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + '\n')
    return row


def latest(rows=None, root=None):
    """Most recent row per method; the ledger itself stays append-only."""
    if rows is None:
        path = _path(root)
        rows = []
        if path.is_file():
            for line in path.read_text(encoding='utf-8').splitlines():
                if line.strip():
                    rows.append(json.loads(line))
    found = {}
    for row in rows:
        found[(row.get('platform'), row.get('method'))] = row
    return found


def summary(root=None, rows=None):
    current = latest(rows, root=root)
    methods, pending = [], []
    for spec in REQUIRED:
        key = (spec['platform'], spec['method'])
        row = current.get(key)
        if row is None:
            pending.append(spec['label'])
            methods.append({**spec, 'status': 'pending', 'count': 0})
        else:
            methods.append({**spec, **row})
    gaps = len(pending)
    return {'required': len(REQUIRED), 'checked': len(REQUIRED) - gaps,
            'gaps': gaps, 'pending': pending, 'methods': methods}


def gaps(root=None):
    return summary(root=root)['pending']


def require_complete(gate='supply', root=None):
    """Refuse a supply claim while any method is unchecked."""
    state = summary(root=root)
    if state['pending']:
        raise RuntimeError(
            f'{gate}: {state["gaps"]} of {state["required"]} source methods were never '
            'checked, so a supply shortfall is not proven: ' + '; '.join(state['pending']))
    return state


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    rec = sub.add_parser('record')
    rec.add_argument('platform')
    rec.add_argument('method')
    rec.add_argument('status', choices=STATUSES)
    rec.add_argument('--count', type=int, default=0)
    rec.add_argument('--detail', default='')
    rec.add_argument('--url', default='')
    rec.add_argument('--error', default='')
    sub.add_parser('status')
    sub.add_parser('require')
    args = parser.parse_args(argv)
    if args.command == 'record':
        print(json.dumps(record(args.platform, args.method, args.status,
                                count=args.count, detail=args.detail,
                                url=args.url, error=args.error),
                         ensure_ascii=False, indent=1))
    elif args.command == 'status':
        print(json.dumps(summary(), ensure_ascii=False, indent=1))
    else:
        state = require_complete()
        print(json.dumps({'complete': True, 'checked': state['checked']}, indent=1))


if __name__ == '__main__':
    main()
