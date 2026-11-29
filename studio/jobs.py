"""The production queue the Studio wizard writes.

A job says: make N videos of this format and topic, two hours apart. It does not
pretend a video exists. Each planned video is attached to the job only when the
pipeline has created its episode folder, so the progress bar cannot run ahead of
the disk.
"""
import re
import secrets
from datetime import datetime, timezone

import catalog
import paths

STATUSES = ('queued', 'producing', 'needs_review', 'done', 'cancelled', 'failed')
MAX_COUNT = 10
MIN_CADENCE = 30
MAX_CADENCE = 24 * 60


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def load(path=None):
    data = paths.read_json(path or paths.JOBS, {}) or {}
    data.setdefault('version', 1)
    data.setdefault('jobs', [])
    return data


def save(data, path=None):
    paths.write_json(path or paths.JOBS, data)
    return data


def jobs(path=None):
    return load(path)['jobs']


def find(job_id, path=None):
    for job in jobs(path):
        if job['id'] == job_id:
            return job
    return None


def _slug(text):
    return re.sub(r'[^a-z0-9]+', '-', str(text).lower()).strip('-')[:40] or 'job'


def validate(payload):
    """Everything the wizard must get right, checked before a job is stored."""
    if not isinstance(payload, dict):
        raise ValueError('A job must be a JSON object')
    fmt = catalog.format_for(payload.get('format') or payload.get('type') or 'top5')
    if fmt['status'] != 'active':
        reason = fmt.get('blocked_reason') or 'its source adapter and payoff gate are not installed yet'
        raise ValueError(f'{fmt["label"]} is a planned format and cannot be queued: {reason}')
    category = fmt['category']
    topic = catalog.resolve_topic(payload.get('topic') or 'random', category=category)
    try:
        count = int(payload.get('count', 1))
    except (TypeError, ValueError):
        raise ValueError('Count must be a whole number from 1 to ' + str(MAX_COUNT))
    if not 1 <= count <= MAX_COUNT:
        raise ValueError(f'Count must be between 1 and {MAX_COUNT}; asked for {count}')
    try:
        cadence = int(payload.get('cadence_minutes', 120))
    except (TypeError, ValueError):
        raise ValueError('Cadence must be a whole number of minutes')
    if not MIN_CADENCE <= cadence <= MAX_CADENCE:
        raise ValueError(f'Cadence must be {MIN_CADENCE}-{MAX_CADENCE} minutes')
    note = str(payload.get('note') or '').strip()
    if len(note) > 500:
        raise ValueError('Note must be 500 characters or fewer')
    if category == 'gaming' and fmt['content_type'] == 'five_things' and topic not in ('random', 'five-things'):
        raise ValueError('The gaming listicle always uses the five-things theme; '
                         'pick the listicle format with topic random')
    if category == 'gaming' and fmt['content_type'] != 'five_things' and topic == 'five-things':
        raise ValueError('The five-things theme only works with the listicle format')
    return {'format': fmt['id'], 'category': category, 'content_type': fmt['content_type'],
            'topic': topic, 'count': count, 'cadence_minutes': cadence, 'note': note}


def create(payload, path=None, now=None):
    clean = validate(payload)
    data = load(path)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
    job = {
        'id': f'job-{stamp}-{_slug(clean["format"])}-{secrets.token_hex(2)}',
        'created_at': now or _now(),
        'status': 'queued',
        **clean,
        'episodes': [],
        'error': None,
        'updated_at': now or _now(),
    }
    data['jobs'].append(job)
    save(data, path)
    return job


def update(job_id, path=None, **fields):
    data = load(path)
    for job in data['jobs']:
        if job['id'] != job_id:
            continue
        if 'status' in fields and fields['status'] not in STATUSES:
            raise ValueError('Unknown job status: ' + str(fields['status']))
        job.update(fields)
        job['updated_at'] = _now()
        save(data, path)
        return job
    raise ValueError('Job does not exist: ' + str(job_id))


def cancel(job_id, path=None):
    job = find(job_id, path)
    if not job:
        raise ValueError('Job does not exist: ' + str(job_id))
    if job['status'] in ('done', 'cancelled'):
        raise ValueError('Job is already ' + job['status'])
    return update(job_id, path, status='cancelled')


def attach_episode(job_id, episode_id, path=None):
    if not str(episode_id or '').strip():
        raise ValueError('Episode id is required')
    data = load(path)
    for job in data['jobs']:
        if job['id'] != job_id:
            continue
        if job['status'] in ('cancelled', 'failed'):
            raise ValueError('Cannot attach work to a ' + job['status'] + ' job')
        if episode_id in job['episodes']:
            raise ValueError('Episode is already attached to this job')
        if len(job['episodes']) >= job['count']:
            raise ValueError('Job already has its planned ' + str(job['count']) + ' videos')
        job['episodes'].append(episode_id)
        job['status'] = 'done' if len(job['episodes']) >= job['count'] else 'producing'
        job['updated_at'] = _now()
        save(data, path)
        return job
    raise ValueError('Job does not exist: ' + str(job_id))


def progress(job):
    planned = int(job.get('count') or 0)
    created = len(job.get('episodes') or [])
    return {'created': created, 'planned': planned,
            'percent': round(created / planned * 100) if planned else 0}


def summary(path=None):
    rows = jobs(path)
    counts = {status: 0 for status in STATUSES}
    categories = {}
    for job in rows:
        counts[job.get('status', 'queued')] = counts.get(job.get('status', 'queued'), 0) + 1
        name = job.get('category') or 'gaming'
        bucket = categories.setdefault(name, {'jobs': 0, 'planned_videos': 0, 'created_videos': 0})
        bucket['jobs'] += 1
        if job.get('status') != 'cancelled':
            bucket['planned_videos'] += int(job.get('count') or 0)
            bucket['created_videos'] += len(job.get('episodes') or [])
    planned = sum(int(job.get('count') or 0) for job in rows if job.get('status') != 'cancelled')
    created = sum(len(job.get('episodes') or []) for job in rows if job.get('status') != 'cancelled')
    return {'jobs': len(rows), 'by_status': counts, 'by_category': categories,
            'planned_videos': planned, 'created_videos': created}
