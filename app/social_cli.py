"""Publish reviewed exports and collect performance with the user's own apps.

Deliberately narrow: it uploads an export that already passed review, records a
receipt only after the platform returns a real id, and appends raw counters.
It does not write captions, choose clips, or invent metrics.
"""
import argparse
import json
import re
import sys
from datetime import datetime, timezone

import clip_batches
import top5_engine
from social import api, credentials, google_auth, instagram, perf, youtube
from top5_engine import ROOT, canonical, digest, folder, now, read, runtime_environment, write

SETTINGS = ROOT / 'top5' / 'settings.json'
ANALYTICS_MAP = {
    'views': 'views', 'likes': 'likes', 'comments': 'comments', 'shares': 'shares',
    'estimatedMinutesWatched': 'watch_minutes', 'averageViewDuration': 'average_view_duration',
    'averageViewPercentage': 'average_view_percentage', 'subscribersGained': 'subscribers_gained',
}


def settings():
    return read(SETTINGS)


def handle(platform):
    return settings()[platform]['handle']


def target(args):
    """Resolve either a Top 5 episode or one clip inside a batch."""
    if getattr(args, 'clip', None) or getattr(args, 'batch', None):
        if not (getattr(args, 'batch', None) and getattr(args, 'clip', None)):
            raise ValueError('Pass both --batch and --clip for a clip-batch target')
        batch = clip_batches.folder(args.batch)
        authorization = read(batch / 'batch.json').get('publication_authorization') or {}
        if authorization.get('requested_by') != 'user' or not authorization.get('scope'):
            raise ValueError('batch.json needs the current user publication_authorization before uploading')
        clip = args.clip
        project = clip_batches.clip_folder(batch, clip) / 'project'
        return {'kind': 'clip', 'batch_folder': batch, 'clip_id': clip, 'folder': batch,
                'project': project, 'state_path': project.parent / 'state.json',
                'receipt_path': project.parent / 'publication-receipt.json'}
    if not getattr(args, 'episode', None):
        raise ValueError('Name an --episode, or a --batch with --clip')
    episode = folder(args.episode)
    return {'kind': 'episode', 'folder': episode, 'project': episode / 'project',
            'state_path': episode / 'state.json',
            'receipt_path': episode / 'publication-receipt.json'}


def reviewed(item, platform):
    """Refuse to publish anything except the exact reviewed export."""
    state = read(item['state_path'])
    if state.get('status') != 'ready':
        raise ValueError('Only a reviewed, ready export can be published (current status: '
                         + str(state.get('status')) + ')')
    export = item['project'] / 'short.mp4'
    if not export.is_file():
        raise ValueError('Missing export: ' + str(export))
    sha = digest(export)
    if state.get('export_sha256') != sha:
        raise ValueError('Export changed since review; rebuild and review the current file')
    for name in ('audio-review.json', 'visual-review.json'):
        report = read(item['project'] / name)
        if report.get('passed') is not True or report.get('export_sha256') != sha:
            raise ValueError(name + ' does not match the current export')
    receipt = read(item['receipt_path']) if item['receipt_path'].exists() else {}
    if (receipt.get(platform) or {}).get('status') == 'published':
        raise ValueError('Already published on ' + platform + '; inspect the account, do not duplicate')
    return export, sha


def metadata(item):
    project = item['project']
    meta = read(project / 'publish-metadata.json')
    title = (meta.get('title') or '').strip()
    if not title:
        raise ValueError('publish-metadata.json has no title')
    description = (project / 'youtube-description.txt').read_text(encoding='utf-8-sig').strip()
    caption = (project / 'instagram-caption.txt').read_text(encoding='utf-8-sig').strip()
    return title, description, caption


def hashtags(description):
    seen = []
    for tag in re.findall(r'#([A-Za-z0-9_]+)', description or ''):
        if tag not in seen:
            seen.append(tag)
    return seen[:15]


def record(item, platform, url, evidence):
    if item['kind'] == 'episode':
        return top5_engine.record_publish(item['folder'], platform, url, handle(platform), evidence, True)
    return clip_batches.record(item['batch_folder'], item['clip_id'], platform, url, handle(platform), evidence)


def evidence_file(item, name):
    return item['project'] / name


def youtube_upload(args):
    if not args.authorized:
        raise ValueError('Pass --authorized only when the current user request approves this upload')
    item = target(args)
    export, sha = reviewed(item, 'youtube')
    title, description, _ = metadata(item)
    if not args.publish_at and args.privacy == 'private':
        raise ValueError('A private upload without --publish-at would never go public; '
                         'set --publish-at or choose public/unlisted')
    result = youtube.YouTube(credentials.platform('youtube')).upload(
        export, title, description, tags=hashtags(description), when=args.publish_at,
        privacy=args.privacy, made_for_kids=False, notify=not args.no_notify)
    evidence = evidence_file(item, 'youtube-upload-response.json')
    write(evidence, {'platform': 'youtube', 'api': 'YouTube Data API v3 videos.insert',
                     'video_id': result['id'], 'url': result['url'],
                     'scheduled_for': result['scheduled_for'], 'privacy': result['privacy'],
                     'export_sha256': sha,
                     'authorization': {'requested_by': 'user', 'recorded_at': now()},
                     'recorded_at': now()})
    receipt = record(item, 'youtube', result['url'], str(evidence))
    return {'platform': 'youtube', 'video_id': result['id'], 'url': result['url'],
            'scheduled_for': result['scheduled_for'], 'receipt': receipt}


def instagram_publish(args):
    if not args.authorized:
        raise ValueError('Pass --authorized only when the current user request approves this post')
    item = target(args)
    _, sha = reviewed(item, 'instagram')
    _, _, caption = metadata(item)
    client = instagram.Instagram(credentials.platform('instagram'))
    account = client.account()
    expected = handle('instagram').lstrip('@').lower()
    if (account.get('username') or '').lower() != expected:
        raise ValueError(f'Authorised Instagram account is @{account.get("username")}, expected @{expected}')
    container = client.create_reel(args.video_url, caption)
    client.wait(container, timeout=args.wait)
    media = client.publish(container)
    info = client.permalink(media)
    url = info['permalink']
    evidence = evidence_file(item, 'instagram-publish-response.json')
    write(evidence, {'platform': 'instagram', 'api': 'Instagram Graph API media_publish',
                     'container_id': container, 'media_id': media, 'url': url,
                     'account': account.get('username'), 'export_sha256': sha,
                     'video_url': args.video_url,
                     'authorization': {'requested_by': 'user', 'recorded_at': now()},
                     'recorded_at': now()})
    receipt = record(item, 'instagram', url, str(evidence))
    return {'platform': 'instagram', 'media_id': media, 'url': url, 'receipt': receipt}


def sample(args):
    item = target(args)
    receipt = read(item['receipt_path']) if item['receipt_path'].exists() else {}
    results = []
    published_youtube = (receipt.get('youtube') or {}).get('url')
    published_instagram = (receipt.get('instagram') or {}).get('url')
    if published_youtube:
        ident = canonical(published_youtube)
        client = youtube.YouTube(credentials.platform('youtube'))
        values = dict(client.statistics(ident.split(':', 1)[1]))
        note = None
        start = args.start or (receipt['youtube'].get('verified_at') or now())[:10]
        end = args.end or datetime.now(timezone.utc).date().isoformat()
        try:
            raw = client.analytics(ident.split(':', 1)[1], start, end)
            values.update({ANALYTICS_MAP[key]: value for key, value in raw.items() if key in ANALYTICS_MAP})
        except api.HttpError as error:
            note = 'Analytics API unavailable: ' + str(error)[:300]
        results.append(perf.record('youtube', published_youtube, values, 'youtube-data-api',
                                   observed_at=now(), note=note))
    if published_instagram:
        client = instagram.Instagram(credentials.platform('instagram'))
        ident = canonical(published_instagram)
        values = client.insights(ident.split(':', 1)[1])
        results.append(perf.record('instagram', published_instagram, values, 'instagram-graph-api',
                                   observed_at=now()))
    if not results:
        raise ValueError('Nothing published for this target yet; there is nothing to sample')
    return {'target': item['kind'], 'samples': results}


def report(args):
    if args.all:
        return {'posted': perf.summary()}
    item = target(args)
    receipt = read(item['receipt_path']) if item['receipt_path'].exists() else {}
    rows = []
    for platform in ('youtube', 'instagram'):
        url = (receipt.get(platform) or {}).get('url')
        if url:
            rows.append(perf.growth(platform, url))
    if not rows:
        raise ValueError('No recorded publication for this target')
    return {'target': item['kind'], 'performance': rows}


def check(args):
    item = target(args)
    state = read(item['state_path'])
    export = item['project'] / 'short.mp4'
    sha = digest(export) if export.is_file() else None
    receipt = read(item['receipt_path']) if item['receipt_path'].exists() else {}
    platforms = {}
    for platform in ('youtube', 'instagram'):
        issues = []
        if state.get('status') != 'ready':
            issues.append('state is ' + str(state.get('status')))
        if not sha or state.get('export_sha256') != sha:
            issues.append('export hash missing or changed since review')
        for name in ('audio-review.json', 'visual-review.json'):
            report_file = item['project'] / name
            if not report_file.exists():
                issues.append(name + ' missing')
                continue
            report = read(report_file)
            if report.get('passed') is not True or report.get('export_sha256') != sha:
                issues.append(name + ' does not match the export')
        status = (receipt.get(platform) or {}).get('status', 'not_published')
        if status == 'published':
            issues.append('already published; record a new post only for a new export')
        platforms[platform] = {'ready': not issues, 'issues': issues, 'status': status}
    return {'target': item['kind'], 'export_sha256': sha, 'platforms': platforms}


def youtube_login(args):
    expected = args.channel or settings()['youtube'].get('channel_id')
    result = google_auth.authorize(args.client, expected_channel=expected, timeout=args.timeout)
    return {'saved': result['saved'],
            'channel': {key: result['channel'].get(key) for key in ('id', 'title', 'handle')}}


def doctor(args):
    result = {'credentials': credentials.presence(), 'path': str(credentials.path())}
    if not args.check:
        return result
    checks = {}
    if result['credentials']['youtube']['ready']:
        try:
            checks['youtube'] = youtube.YouTube(credentials.platform('youtube')).channel()
        except ValueError as error:
            checks['youtube'] = {'error': str(error)}
    if result['credentials']['instagram']['ready']:
        try:
            checks['instagram'] = instagram.Instagram(credentials.platform('instagram')).account()
        except ValueError as error:
            checks['instagram'] = {'error': str(error)}
    result['identity'] = checks
    return result


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    runtime_environment()
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    d = sub.add_parser('doctor', help='Show credential readiness; --check verifies the signed-in accounts')
    d.add_argument('--check', action='store_true')

    g = sub.add_parser('youtube-login', help='One-time browser consent; stores only a refresh token')
    g.add_argument('--client', required=True, help='Desktop-app OAuth client JSON from Google Cloud')
    g.add_argument('--channel', help='Expected channel id (defaults to top5/settings.json)')
    g.add_argument('--timeout', type=int, default=300)

    for name in ('check', 'sample', 'report'):
        q = sub.add_parser(name)
        q.add_argument('--episode')
        q.add_argument('--batch')
        q.add_argument('--clip')

    y = sub.add_parser('youtube-upload')
    y.add_argument('--episode')
    y.add_argument('--batch')
    y.add_argument('--clip')
    y.add_argument('--publish-at', help='ISO 8601 with offset, e.g. 2026-11-21T13:00:00+05:30')
    y.add_argument('--privacy', choices=('private', 'unlisted', 'public'), default='private')
    y.add_argument('--no-notify', action='store_true')
    y.add_argument('--authorized', action='store_true')

    i = sub.add_parser('instagram-publish')
    i.add_argument('--episode')
    i.add_argument('--batch')
    i.add_argument('--clip')
    i.add_argument('--video-url', required=True, help='Public HTTPS URL of the exact reviewed export')
    i.add_argument('--wait', type=int, default=900)
    i.add_argument('--authorized', action='store_true')

    sub.choices['report'].add_argument('--all', action='store_true')
    sub.choices['sample'].add_argument('--start', help='Analytics start date YYYY-MM-DD')
    sub.choices['sample'].add_argument('--end', help='Analytics end date YYYY-MM-DD')

    args = parser.parse_args()
    try:
        if args.command == 'doctor':
            print(json.dumps(doctor(args), ensure_ascii=False, indent=2)); return
        if args.command == 'check':
            print(json.dumps(check(args), ensure_ascii=False, indent=2)); return
        if args.command == 'youtube-login':
            print(json.dumps(youtube_login(args), ensure_ascii=False, indent=2)); return
        result = (youtube_upload(args) if args.command == 'youtube-upload'
                  else instagram_publish(args) if args.command == 'instagram-publish'
                  else sample(args) if args.command == 'sample' else report(args))
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except ValueError as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        raise SystemExit(2)


if __name__ == '__main__':
    main()
