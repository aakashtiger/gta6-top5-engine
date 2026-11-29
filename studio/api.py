"""Local web API for the Studio control room.

Run it with `Studio.cmd` or:
    .venv\\Scripts\\python.exe -m uvicorn studio.api:create_app --factory --port 8765

Every route is a thin read over disk, except the job routes and the explicit
schedule route. Nothing publishes without the literal confirmation token.
"""
import subprocess
import sys
from datetime import datetime, timedelta, timezone

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

import analytics as analytics_mod
import catalog
import jobs as jobs_mod
import library
import paths
import publish_schedule
import systemview

STATIC = paths.ROOT / 'studio' / 'static'
CONFIRM = 'SCHEDULE'
IST = timezone(timedelta(hours=5, minutes=30))


def _now():
    return datetime.now(timezone.utc)


def worker_health(now=None):
    now = now or _now()
    status = paths.read_json(paths.WORKER_STATUS, None)
    if not status:
        return {'running': False, 'reason': 'No heartbeat file; the worker is not running.'}
    try:
        beat = datetime.fromisoformat(str(status.get('heartbeat_at')).replace('Z', '+00:00'))
        if beat.tzinfo is None:
            beat = beat.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return {'running': False, 'reason': 'Heartbeat file is unreadable.'}
    age = (now - beat).total_seconds()
    return {'running': age < 300, 'age_seconds': round(age), 'pid': status.get('pid'),
            'next_slot': status.get('next_slot'), 'pending': status.get('pending'),
            'reason': None if age < 300 else 'Heartbeat is older than five minutes.'}


def overview():
    rows = library.videos()
    config = paths.settings()
    return {
        'now': _now().isoformat(timespec='seconds'),
        'cadence_minutes': publish_schedule.gap_minutes(),
        'schedule_only': bool(config.get('schedule_only')),
        'next_slot': publish_schedule.iso(publish_schedule.next_slot()),
        'worker': worker_health(),
        'videos': library.counts(rows),
        'categories': library.category_counts(rows),
        'jobs': jobs_mod.summary(),
        'accounts': {'youtube': config.get('youtube', {}).get('handle'),
                     'instagram': config.get('instagram', {}).get('handle')},
    }


def schedule_entries():
    rows = []
    for entry in publish_schedule.entries():
        rows.append({'id': entry.get('id'), 'run_at': entry.get('run_at'),
                     'platform': entry.get('platform'), 'status': entry.get('status'),
                     'label': entry.get('label'), 'url': entry.get('url'),
                     'target': entry.get('target')})
    return sorted(rows, key=lambda row: row.get('run_at') or '')


def schedule_plan(video_id):
    """What would be queued, without touching the platforms."""
    video = library.find(video_id)
    if not video:
        raise HTTPException(404, 'Unknown video: ' + str(video_id))
    if video['platforms']:
        raise HTTPException(409, 'Video already has a platform post; refusing a duplicate')
    if not video['has_export']:
        raise HTTPException(409, 'No reviewed export on disk for this video')
    slot = publish_schedule.next_slot()
    target = {'episode': video['id']} if video['kind'] != 'standalone' else {'clip': video['id']}
    return {'video': video['id'], 'kind': video['kind'], 'slot': publish_schedule.iso(slot),
            'slot_local': publish_schedule.iso(slot.astimezone(IST)),
            'cadence_minutes': publish_schedule.gap_minutes(), 'target': target,
            'confirm_token': CONFIRM}


def queue_video(video_id, confirm):
    plan = schedule_plan(video_id)
    if confirm != CONFIRM:
        raise HTTPException(400, f'Pass confirm: "{CONFIRM}" to queue this slot')
    argv = ['top5.py', 'social', 'schedule', '--authorized']
    if plan['kind'] == 'standalone':
        argv += ['--clip', video_id]
    else:
        argv += ['--episode', video_id]
    result = subprocess.run([sys.executable] + [str(paths.ROOT / argv[0])] + argv[1:],
                            cwd=str(paths.ROOT), capture_output=True, text=True,
                            encoding='utf-8', errors='replace', timeout=1800)
    if result.returncode != 0:
        raise HTTPException(502, (result.stderr or result.stdout or 'schedule failed')[-800:])
    return {'queued': True, 'plan': plan, 'output': (result.stdout or '').strip()[-1200:]}


def create_app():
    app = FastAPI(title='Content Studio', version='1.0')

    @app.get('/api/overview')
    def get_overview():
        return overview()

    @app.get('/api/videos')
    def get_videos():
        return {'videos': analytics_mod.enrich(library.videos())}

    @app.get('/api/schedule')
    def get_schedule():
        return {'next_slot': publish_schedule.iso(publish_schedule.next_slot()),
                'entries': schedule_entries(), 'worker': worker_health()}

    @app.get('/api/analytics')
    def get_analytics():
        data = analytics_mod.findings(library.videos())
        from editorial import metrics as editorial_metrics
        data['metrics'] = editorial_metrics.vocabulary()
        return data

    @app.get('/api/catalog')
    def get_catalog():
        return {'categories': catalog.categories(), 'formats': catalog.formats(),
                'topics': catalog.topics(), 'max_count': jobs_mod.MAX_COUNT}

    @app.get('/api/categories')
    def get_categories():
        return {'categories': catalog.categories()}

    @app.get('/api/system')
    def get_system():
        return systemview.snapshot()

    @app.get('/api/jobs')
    def get_jobs():
        rows = jobs_mod.jobs()
        return {'jobs': [{**job, 'progress': jobs_mod.progress(job)} for job in rows],
                'summary': jobs_mod.summary()}

    @app.post('/api/jobs')
    def post_job(payload: dict = Body(...)):
        try:
            job = jobs_mod.create(payload)
        except ValueError as error:
            raise HTTPException(400, str(error))
        return {'job': job, 'progress': jobs_mod.progress(job)}

    @app.post('/api/jobs/{job_id}/cancel')
    def post_cancel(job_id: str):
        try:
            return {'job': jobs_mod.cancel(job_id)}
        except ValueError as error:
            raise HTTPException(400, str(error))

    @app.get('/api/schedule/plan/{video_id}')
    def get_plan(video_id: str):
        return schedule_plan(video_id)

    @app.post('/api/schedule/queue/{video_id}')
    def post_queue(video_id: str, payload: dict = Body(default={})):
        return queue_video(video_id, (payload or {}).get('confirm'))

    @app.get('/api/brief')
    def get_brief():
        import top5_engine
        return {'brief': top5_engine.brief_text()}

    @app.get('/')
    def index():
        return FileResponse(STATIC / 'index.html')

    app.mount('/static', StaticFiles(directory=str(STATIC)), name='static')
    return app
