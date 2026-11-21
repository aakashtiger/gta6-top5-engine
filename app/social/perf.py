"""Append-only performance samples for published posts.

One sample is a snapshot; two samples are measured growth. A counter the
platform did not return stays absent instead of being stored as zero.
"""
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from top5_engine import canonical, write
from workspace import ROOT

FILE = ROOT / 'data' / 'social-performance.json'
FIELDS = {
    'youtube': ('views', 'likes', 'comments', 'shares', 'watch_minutes',
                'average_view_duration', 'average_view_percentage', 'subscribers_gained'),
    'instagram': ('views', 'reach', 'likes', 'comments', 'shares', 'saved'),
}
PREFERRED = ('views', 'reach', 'likes', 'comments', 'shares', 'saved', 'watch_minutes')


def number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return int(value) if value.is_integer() else value


def stamp(value):
    if not value:
        raise ValueError('A sample needs an observed_at timestamp')
    try:
        moment = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        raise ValueError('observed_at must be ISO 8601') from None
    if moment.tzinfo is None:
        raise ValueError('observed_at needs an explicit UTC offset')
    return moment.astimezone(timezone.utc).isoformat(timespec='seconds')


def clean(platform, values):
    if platform not in FIELDS:
        raise ValueError('Unknown performance platform: ' + platform)
    unknown = sorted(set(values) - set(FIELDS[platform]))
    if unknown:
        raise ValueError(f'Unsupported {platform} metrics: ' + ', '.join(unknown))
    result = {}
    for key, raw in values.items():
        if raw is None:
            continue
        value = number(raw)
        if value is None:
            raise ValueError(f'{key} must be a finite non-negative number')
        result[key] = value
    if not result:
        raise ValueError('No usable counters were returned; refuse to store an empty sample')
    return result


def key(platform, url):
    text = str(url)
    if text.startswith(platform + ':'):
        return text
    ident = canonical(text)
    if not ident.startswith(platform + ':'):
        raise ValueError(f'Not a {platform} post URL: {url}')
    return ident


def load(path=None):
    path = Path(path or FILE)
    if not path.exists():
        return {'version': 1, 'posts': {}}
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    data.setdefault('posts', {})
    return data


def record(platform, url, values, source, observed_at=None, note=None, path=None):
    ident = key(platform, url)
    entry = {'observed_at': stamp(observed_at or datetime.now(timezone.utc).isoformat()), 'source': source}
    entry.update(clean(platform, values))
    if note:
        entry['note'] = str(note)
    file = Path(path or FILE)
    data = load(file)
    rows = data['posts'].setdefault(ident, [])
    rows.append(entry)
    rows.sort(key=lambda row: row['observed_at'])
    write(file, data)
    return {'key': ident, 'samples': len(rows), 'entry': entry}


def history(platform, url, path=None):
    return list(load(path)['posts'].get(key(platform, url), []))


def growth(platform, url, path=None):
    rows = history(platform, url, path=path)
    ident = key(platform, url)
    if len(rows) < 2:
        return {'key': ident, 'samples': len(rows), 'state': 'snapshot',
                'detail': 'One sample is a snapshot; collect another to measure growth'}
    first, last = rows[0], rows[-1]
    field = next((name for name in PREFERRED if name in first and name in last), None)
    if not field:
        return {'key': ident, 'samples': len(rows), 'state': 'unknown',
                'detail': 'Samples share no comparable counter'}
    hours = (datetime.fromisoformat(last['observed_at']) - datetime.fromisoformat(first['observed_at'])).total_seconds() / 3600
    if hours <= 0:
        return {'key': ident, 'samples': len(rows), 'state': 'snapshot',
                'detail': 'Samples share a timestamp; no elapsed time'}
    delta = last[field] - first[field]
    return {'key': ident, 'samples': len(rows), 'state': 'measured', 'field': field,
            'first': first[field], 'last': last[field], 'delta': delta,
            'hours': round(hours, 2), 'per_hour': round(delta / hours, 2),
            'first_at': first['observed_at'], 'last_at': last['observed_at']}


def summary(path=None):
    data = load(path)
    result = []
    for ident, rows in sorted(data['posts'].items()):
        platform = ident.split(':', 1)[0]
        if platform not in FIELDS:
            continue
        result.append({'key': ident, 'samples': len(rows), 'latest': rows[-1],
                       'growth': growth(platform, ident, path=path)})
    return result
