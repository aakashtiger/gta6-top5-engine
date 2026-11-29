"""Read-only view of every video the pipeline has built or published.

A video is one exported short, not one post: a Top 5 episode, a five-things
listicle and a standalone clip are all single videos with two platform posts.
Nothing here is inferred when the files are absent; the fields stay null and the
UI shows the gap instead of a guess.
"""
from datetime import datetime, timezone
from pathlib import Path

import paths

KIND_BY_CONTENT = {'five_things': 'listicle', 'top5': 'top5', 'single_best': 'standalone',
                   'single_clip_batch': 'standalone'}

FORMAT_BY_KIND = {'top5': 'gaming-top5', 'listicle': 'gaming-listicle',
                  'standalone': 'gaming-standalone'}

CATEGORY_LABELS = {'gaming': 'Gaming', 'kitchen': 'Kitchen finds',
                   'news': 'News & updates', 'garden': 'Garden hacks'}

VIDEO_FOLDER = {
    'top5': ('episode.json', 'publication-receipt.json', 'state.json'),
}


def _time(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _iso(value):
    moment = _time(value)
    return moment.isoformat() if moment else None


def _platforms(receipt):
    found = {}
    for platform in ('youtube', 'instagram'):
        row = receipt.get(platform) or {}
        if row.get('status') == 'published' and row.get('url'):
            found[platform] = {
                'url': row['url'],
                'account': row.get('account'),
                'verified_at': _iso(row.get('verified_at')),
                'export_sha256': row.get('export_sha256'),
            }
    return found


def _duration(project):
    plan = paths.read_json(Path(project) / 'edit-plan.json', {}) or {}
    value = plan.get('duration')
    return round(float(value), 2) if isinstance(value, (int, float)) else None


def _video(video_id, kind, title, theme, folder, created_at, state, receipt, project,
           category=None, format_id=None):
    platforms = _platforms(receipt or {})
    status = (state or {}).get('status') or 'unknown'
    if len(platforms) == 2:
        status = 'published'
    elif platforms:
        status = 'part_published'
    moments = [row.get('verified_at') for row in platforms.values() if row.get('verified_at')]
    published_at = min(moments) if moments else None
    return {
        'id': video_id,
        'kind': kind,
        'format': format_id or FORMAT_BY_KIND.get(kind, kind),
        'category': category or 'gaming',
        'title': title,
        'theme': theme,
        'status': status,
        'created_at': _iso(created_at),
        'published_at': published_at,
        'platforms': platforms,
        'export_sha256': ((state or {}).get('export_sha256')
                          or next((row.get('export_sha256') for row in platforms.values()
                                   if row.get('export_sha256')), None)),
        'duration_seconds': _duration(project) if project else None,
        'folder': str(folder),
        'has_export': bool(project and (Path(project) / 'short.mp4').exists()),
    }


def top5_videos(base=None):
    found = []
    for folder in sorted((base or paths.TOP5).glob('*/episode.json')):
        run = folder.parent
        episode = paths.read_json(folder, None)
        if not isinstance(episode, dict):
            # No readable manifest means no video to claim. Skipping is honest;
            # inventing a row from the folder name would not be.
            continue
        receipt = paths.read_json(run / 'publication-receipt.json', {}) or {}
        state = paths.read_json(run / 'state.json', {}) or {}
        kind = KIND_BY_CONTENT.get(episode.get('content_type'), 'top5')
        found.append(_video(episode.get('id') or run.name, kind,
                            episode.get('title') or run.name, episode.get('theme'),
                            run, episode.get('created_at'), state, receipt, run / 'project',
                            category=episode.get('category') or 'gaming',
                            format_id=episode.get('format') or FORMAT_BY_KIND.get(kind)))
    return found


def clip_videos(base=None):
    found = []
    for manifest in sorted((base or paths.CLIPS).glob('*/batch.json')):
        batch = manifest.parent
        data = paths.read_json(manifest, {}) or {}
        mode = data.get('mode', 'single_clip_batch')
        kind = KIND_BY_CONTENT.get(mode, 'standalone')
        for clip in data.get('clips') or []:
            run = batch / 'videos' / str(clip.get('id'))
            receipt = paths.read_json(run / 'publication-receipt.json', {}) or {}
            state = paths.read_json(run / 'state.json', {}) or {}
            found.append(_video(str(clip.get('id')), kind,
                                clip.get('title') or str(clip.get('id')),
                                data.get('theme'), run,
                                clip.get('created_at') or data.get('created_at'),
                                state, receipt, run / 'project',
                                category=(clip.get('category') or data.get('category') or 'gaming'),
                                format_id=(clip.get('format') or data.get('format')
                                           or FORMAT_BY_KIND.get(kind))))
    return found


def videos():
    rows = top5_videos() + clip_videos()
    rows.sort(key=lambda row: (row.get('published_at') or row.get('created_at') or ''), reverse=True)
    return rows


def find(video_id):
    for row in videos():
        if row['id'] == video_id:
            return row
    return None


def counts(rows=None):
    rows = videos() if rows is None else rows
    result = {'total': len(rows), 'published': 0, 'part_published': 0, 'unpublished': 0}
    for row in rows:
        if row['status'] == 'published':
            result['published'] += 1
        elif row['status'] == 'part_published':
            result['part_published'] += 1
        else:
            result['unpublished'] += 1
    return result


def category_counts(rows=None):
    """Per-category video counts without inventing rows for empty categories."""
    rows = videos() if rows is None else rows
    result = {}
    for row in rows:
        name = row.get('category') or 'gaming'
        bucket = result.setdefault(name, {'label': CATEGORY_LABELS.get(name, name.title()),
                                          'total': 0, 'published': 0, 'unpublished': 0})
        bucket['total'] += 1
        if row['status'] == 'published':
            bucket['published'] += 1
        else:
            bucket['unpublished'] += 1
    return result


def ready_to_schedule(rows=None):
    """A reviewed export that has not been posted anywhere yet."""
    rows = videos() if rows is None else rows
    return [row for row in rows
            if row['has_export'] and not row['platforms']
            and (row['status'] in ('ready', 'reviewed', 'checked'))]
