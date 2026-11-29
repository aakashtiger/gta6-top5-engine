"""Performance maths over the samples the social CLI actually recorded.

The rule is simple: a number exists only if the platform returned it. When a post
has one sample it is a snapshot, not growth; when a format has fewer than two
sampled videos it is not ranked. The overview says which of those applies rather
than filling the gap with a guess.
"""
import re
from datetime import datetime, timezone

import paths

METRICS = ('views', 'likes', 'comments')
YOUTUBE = re.compile(r'/shorts/([A-Za-z0-9_-]+)')
INSTAGRAM = re.compile(r'/(?:reel|p|tv)/([A-Za-z0-9_-]+)')


def post_key(platform, url):
    if not url:
        return None
    pattern = YOUTUBE if platform == 'youtube' else INSTAGRAM
    found = pattern.search(url)
    return platform + ':' + found.group(1) if found else None


def _moment(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def load_samples(path=None):
    data = paths.read_json(path or paths.PERFORMANCE, {}) or {}
    return data.get('posts') or {}


def summary(samples):
    """Latest values and measured growth for one post's samples."""
    rows = [row for row in samples or [] if isinstance(row, dict)]
    rows.sort(key=lambda row: str(row.get('observed_at') or ''))
    if not rows:
        return {'samples': 0, 'latest': None, 'growth': None, 'hours': None}
    latest = rows[-1]
    values = {name: latest.get(name) for name in METRICS if latest.get(name) is not None}
    growth = None
    hours = None
    if len(rows) >= 2:
        first = rows[0]
        if first.get('views') is not None and latest.get('views') is not None:
            first_at, last_at = _moment(first.get('observed_at')), _moment(latest.get('observed_at'))
            delta = latest['views'] - first['views']
            growth = {'views': delta, 'likes': (latest.get('likes') or 0) - (first.get('likes') or 0),
                      'comments': (latest.get('comments') or 0) - (first.get('comments') or 0),
                      'views_per_hour': None}
            if first_at and last_at and last_at > first_at:
                hours = round((last_at - first_at).total_seconds() / 3600, 2)
                growth['views_per_hour'] = round(delta / hours, 1) if hours else None
    return {'samples': len(rows), 'latest': values, 'observed_at': latest.get('observed_at'),
            'growth': growth, 'hours': hours}


def enrich(videos, samples=None):
    """Attach per-platform samples and the best available total to each video."""
    samples = load_samples() if samples is None else samples
    out = []
    for video in videos:
        platforms = {}
        total_views = 0
        measured = False
        for platform, post in (video.get('platforms') or {}).items():
            key = post_key(platform, post.get('url'))
            detail = summary(samples.get(key)) if key else summary([])
            platforms[platform] = {**post, 'key': key, **detail}
            if detail['latest'] and detail['latest'].get('views') is not None:
                total_views += detail['latest']['views']
                measured = True
        out.append({**video, 'performance': platforms,
                    'measured_views': total_views if measured else None})
    return out


def overview(rows=None, samples=None):
    """Aggregates that survive missing data, plus the reasons for each gap."""
    samples = load_samples() if samples is None else samples
    videos = enrich(rows or [], samples)
    published = [row for row in videos if row.get('platforms')]
    posts = [(row, platform, detail) for row in videos
             for platform, detail in (row.get('performance') or {}).items()]
    measured = [(row, platform, detail) for row, platform, detail in posts
                if detail.get('latest') and detail['latest'].get('views') is not None]
    totals = {name: sum(detail['latest'].get(name) or 0 for _, _, detail in measured)
              for name in METRICS}
    growth_rows = [(row, platform, detail) for row, platform, detail in measured
                   if detail.get('growth')]
    by_format = {}
    for row in videos:
        bucket = by_format.setdefault(row['kind'], {'videos': 0, 'measured': 0, 'views': 0})
        bucket['videos'] += 1
        if row.get('measured_views') is not None:
            bucket['measured'] += 1
            bucket['views'] += row['measured_views']
    ranked = sorted([row for row in videos if row.get('measured_views') is not None],
                    key=lambda row: row['measured_views'], reverse=True)
    notes = []
    if not posts:
        notes.append('No published post has been sampled yet, so no performance claim is possible.')
    elif not measured:
        notes.append('Posts exist but the sample store has no views for them yet.')
    if len(growth_rows) < 2:
        notes.append('Fewer than two posts have two or more samples, so growth ranking is unavailable.')
    for kind, bucket in sorted(by_format.items()):
        if bucket['videos'] >= 2 and bucket['measured'] < 2:
            notes.append(f'{kind}: only {bucket["measured"]} of {bucket["videos"]} videos have samples.')
    return {
        'videos': len(videos),
        'published_videos': len(published),
        'posts': len(posts),
        'sampled_posts': len(measured),
        'totals': totals if measured else None,
        'by_format': by_format,
        'best': ranked[0] if ranked else None,
        'worst': ranked[-1] if len(ranked) > 1 else None,
        'growth': [{'id': row['id'], 'platform': platform, **detail['growth'],
                    'hours': detail.get('hours')} for row, platform, detail in growth_rows],
        'notes': notes,
    }


def findings(rows=None, samples=None):
    """Plain-language 'went well / did not' built from the numbers only."""
    data = overview(rows, samples)
    well, badly = [], []
    best, worst = data.get('best'), data.get('worst')
    if best:
        well.append(f'"{best["title"]}" has the most measured views so far '
                    f'({best["measured_views"]:,} across its posts).')
    if worst and worst['id'] != (best or {}).get('id'):
        badly.append(f'"{worst["title"]}" is the lowest measured video '
                     f'({worst["measured_views"]:,} views); it may need a stronger opening.')
    for row in data.get('growth') or []:
        if row.get('views', 0) > 0:
            well.append(f'{row["platform"]} on {row["id"][:14]} gained {row["views"]:,} views '
                        f'in {row.get("hours")} h.')
        elif row.get('views', 0) == 0:
            badly.append(f'{row["platform"]} on {row["id"][:14]} gained no views between samples.')
    if data['sampled_posts'] < data['posts']:
        badly.append(f'Only {data["sampled_posts"]} of {data["posts"]} posts have any sample; '
                     'run `top5.py social sample` on the rest before comparing them.')
    return {'went_well': well, 'did_not': badly, 'notes': data['notes'], 'overview': data}
