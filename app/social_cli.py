"""Publish reviewed exports and collect performance with the user's own apps.

Deliberately narrow: it uploads an export that already passed review, records a
receipt only after the platform returns a real id, and appends raw counters.
It does not write captions, choose clips, or invent metrics.
"""
import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher

import clip_batches
import publish_schedule
import top5_engine
from social import api, credentials, delivery, google_auth, instagram, instagram_auth, perf, youtube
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
    """Refuse to publish anything except the exact reviewed export.

    A clip or episode that already published on one destination is in
    'publishing', not 'ready'; the remaining destination may still publish as
    long as its own receipt is not already marked published.
    """
    state = read(item['state_path'])
    if state.get('status') not in ('ready', 'publishing', 'finished'):
        raise ValueError('Only a reviewed export awaiting publication can be published (current status: '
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
    entry = receipt.get(platform) or {}
    if entry.get('status') == 'published':
        raise ValueError('Already published on ' + platform + '; inspect the account, do not duplicate')
    if entry.get('status') == 'scheduled':
        raise ValueError('Already scheduled on ' + platform + ' for ' + str(entry.get('scheduled_for'))
                         + '; cancel that slot instead of uploading twice')
    return export, sha


def metadata(item):
    project = item['project']
    meta = read(project / 'publish-metadata.json')
    title = (meta.get('title') or '').strip()
    if not title:
        raise ValueError('publish-metadata.json has no title')
    description = (project / 'youtube-description.txt').read_text(encoding='utf-8-sig').strip() \
        if (project / 'youtube-description.txt').exists() else ''
    caption = (project / 'instagram-caption.txt').read_text(encoding='utf-8-sig').strip() \
        if (project / 'instagram-caption.txt').exists() else ''
    return title, description, caption


def hashtags(description):
    seen = []
    for tag in re.findall(r'#([A-Za-z0-9_]+)', description or ''):
        if tag not in seen:
            seen.append(tag)
    return seen[:15]


def norm(text):
    return ' '.join((text or '').split())


def match_video(videos, title, description, threshold=0.95):
    """Find channel videos whose title matches exactly and description nearly matches."""
    expected_title = norm(title).casefold()
    matches = []
    for video in videos:
        snippet = video.get('snippet') or {}
        if norm(snippet.get('title')).casefold() != expected_title:
            continue
        ratio = SequenceMatcher(None, norm(description), norm(snippet.get('description'))).ratio()
        if ratio >= threshold:
            matches.append({'ratio': round(ratio, 4), 'video': video})
    return matches


def channel_videos(client):
    items, token, pages = [], None, 0
    while pages < 10:
        url = youtube.DATA + '/search?part=snippet&forMine=true&type=video&maxResults=50'
        if token:
            url += '&pageToken=' + token
        value = api.request('GET', url, headers=client.headers()).json()
        items.extend(value.get('items') or [])
        token = value.get('nextPageToken')
        pages += 1
        if not token:
            break
    ids = [item['id']['videoId'] for item in items if (item.get('id') or {}).get('videoId')]
    result = []
    for start in range(0, len(ids), 50):
        chunk = ids[start:start + 50]
        value = api.request('GET', youtube.DATA + '/videos?part=snippet,status,statistics&id=' + ','.join(chunk),
                            headers=client.headers()).json()
        result.extend(value.get('items') or [])
    return result


def reconcile(args):
    """Attach the real channel video to a receipt after a manual upload.

    A human copying an id from Studio can confuse I and l; this checks the
    channel itself, matches title plus description, and either adopts an
    unrecorded manual upload or corrects a mistyped URL. Nothing is written
    without --apply.
    """
    item = target(args)
    title, description, _ = metadata(item)
    if not description:
        raise ValueError('youtube-description.txt is required to identify the channel video')
    receipt = read(item['receipt_path']) if item['receipt_path'].exists() else {}
    recorded = receipt.get('youtube') or {}
    recorded_url = recorded.get('url')
    client = youtube.YouTube(credentials.platform('youtube'))
    videos = channel_videos(client)
    by_id = {video.get('id'): video for video in videos}
    if recorded_url:
        recorded_id = canonical(recorded_url).split(':', 1)[1]
        if recorded_id in by_id:
            video = by_id[recorded_id]
            return {'action': 'none', 'video_id': recorded_id,
                    'privacy': (video.get('status') or {}).get('privacyStatus'),
                    'title': (video.get('snippet') or {}).get('title')}
    matches = match_video(videos, title, description)
    if len(matches) != 1:
        raise ValueError(f'{len(matches)} channel videos match this title and description; '
                         'refusing to guess. Candidates: ' + json.dumps([
                             {'id': entry['video'].get('id'), 'ratio': entry['ratio'],
                              'title': (entry['video'].get('snippet') or {}).get('title')}
                             for entry in matches], ensure_ascii=False))
    candidate = matches[0]['video']
    status = candidate.get('status') or {}
    privacy = status.get('privacyStatus')
    ident = candidate.get('id')
    url = 'https://www.youtube.com/shorts/' + ident
    action = 'correct' if recorded.get('status') == 'published' else 'adopt'
    if action == 'adopt' and privacy == 'private' and not status.get('publishAt'):
        raise ValueError('That video is private with no publishAt, so it is not published yet')
    proposal = {'action': action, 'video_id': ident, 'url': url, 'privacy': privacy,
                'publish_at': status.get('publishAt'), 'match_ratio': matches[0]['ratio'],
                'previous_url': recorded_url, 'apply': bool(args.apply)}
    if not args.apply:
        return proposal
    evidence = evidence_file(item, 'youtube-api-verification.json')
    write(evidence, {'platform': 'youtube', 'api': 'YouTube Data API v3 videos.list',
                     'video': candidate, 'matched_title': title,
                     'description_similarity': matches[0]['ratio'],
                     'recorded_at': now()})
    if action == 'correct':
        recorded = dict(recorded)
        recorded['url'] = url
        recorded['corrections'] = list(recorded.get('corrections') or []) + [{
            'corrected_at': now(), 'from': recorded_url, 'to': url,
            'basis': 'YouTube Data API lookup; unique exact title match and description similarity '
                     f'{matches[0]["ratio"]}'}]
        receipt['youtube'] = recorded
        write(item['receipt_path'], receipt)
        proposal['receipt'] = receipt
    else:
        proposal['receipt'] = record(item, 'youtube', url, str(evidence),
                                     'YouTube Data API videos.list; unique title + description match')
    return proposal


def record(item, platform, url, evidence, verification=None, delivery=None, scheduled_for=None):
    if item['kind'] == 'episode':
        return top5_engine.record_publish(item['folder'], platform, url, handle(platform), evidence, True,
                                          verification, delivery, scheduled_for)
    return clip_batches.record(item['batch_folder'], item['clip_id'], platform, url, handle(platform),
                               evidence, verification, delivery, scheduled_for)


def evidence_file(item, name):
    return item['project'] / name


def youtube_upload(args):
    if not args.authorized:
        raise ValueError('Pass --authorized only when the current user request approves this upload')
    if settings().get('schedule_only') and not args.publish_at:
        raise ValueError('Schedule-only mode: nothing goes live on upload. Use '
                         '`top5.py social schedule --episode ... --authorized` so the video '
                         'enters the two-hour release queue')
    item = target(args)
    export, sha = reviewed(item, 'youtube')
    title, description, _ = metadata(item)
    if not description:
        raise ValueError('youtube-description.txt is empty; publish needs the episode caption')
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
    receipt = record(item, 'youtube', result['url'], str(evidence),
                     'YouTube Data API videos.insert response; video id returned by the platform',
                     scheduled_for=result.get('scheduled_for'))
    return {'platform': 'youtube', 'video_id': result['id'], 'url': result['url'],
            'scheduled_for': result['scheduled_for'], 'receipt': receipt}


def upload_with_retry(client, caption, source, attempts=3):
    """Meta's ingest endpoint intermittently rejects a valid file; retry cleanly.

    ProcessingFailedError leaves no bytes behind in the container, so a retry
    must open a fresh container rather than resuming the failed one.
    """
    last = None
    for attempt in range(attempts):
        container = client.create_reel_upload(caption)
        try:
            return client.upload_video(container, source), container
        except api.HttpError as error:
            last = error
            retriable = ('ProcessingFailedError' in str(error)
                         or 'FILE_NOT_FOUND' in str(error)
                         or error.status in (429, 500, 502, 503, 504))
            print(f'Instagram upload attempt {attempt + 1} failed'
                  + ('; retrying with a fresh container' if retriable and attempt + 1 < attempts else ''),
                  file=sys.stderr, flush=True)
            if not retriable or attempt + 1 >= attempts:
                raise
    raise last


def instagram_publish(args):
    if not args.authorized:
        raise ValueError('Pass --authorized only when the current user request approves this post')
    if settings().get('schedule_only') and not getattr(args, 'from_queue', False):
        raise ValueError('Schedule-only mode: Instagram posts are published from the release '
                         'queue. Use `top5.py social schedule --episode ... --authorized`')
    item = target(args)
    export, sha = reviewed(item, 'instagram')
    _, _, caption = metadata(item)
    if not caption:
        raise ValueError('instagram-caption.txt is empty; Instagram needs the caption')
    client = instagram.Instagram(credentials.platform('instagram'))
    account = client.account()
    expected = handle('instagram').lstrip('@').lower()
    if (account.get('username') or '').lower() != expected:
        raise ValueError(f'Authorised Instagram account is @{account.get("username")}, expected @{expected}')
    if args.video_url:
        method = 'hosted-video-url'
        delivery_record = {'variant': False, 'master_sha256': sha, 'upload_sha256': sha}
        source = None
        container = client.create_reel(args.video_url, caption)
        uploaded = None
    else:
        method = 'resumable-upload'
        source, delivery_record = delivery.instagram_source(export, item['project'])
        print(f'Instagram upload source: {source} ({source.stat().st_size} bytes)', file=sys.stderr,
              flush=True)
        uploaded, container = upload_with_retry(client, caption, source)
    client.wait(container, timeout=args.wait)
    media = client.publish(container)
    info = client.permalink(media)
    url = info['permalink']
    evidence = evidence_file(item, 'instagram-publish-response.json')
    write(evidence, {'platform': 'instagram', 'api': 'Instagram Graph API media_publish',
                     'method': method, 'container_id': container, 'media_id': media, 'url': url,
                     'account': account.get('username'), 'export_sha256': sha,
                     'upload_source': str(source) if source else None,
                     'delivery': delivery_record,
                     'video_url': args.video_url, 'upload': uploaded,
                     'authorization': {'requested_by': 'user', 'recorded_at': now()},
                     'recorded_at': now()})
    receipt = record(item, 'instagram', url, str(evidence),
                     'Instagram Graph API media_publish response; media id and permalink returned by the platform',
                     delivery=delivery_record)
    result = {'platform': 'instagram', 'method': method, 'media_id': media, 'url': url,
              'receipt': receipt}
    if delivery_record.get('variant'):
        result['delivery'] = {key: delivery_record[key]
                              for key in ('reason', 'master_sha256', 'variant_sha256')}
    return result


IST = timezone(timedelta(hours=5, minutes=30))


def local_time(value):
    return publish_schedule.parse(value).astimezone(IST).isoformat(timespec='minutes')


def slug(text):
    return re.sub(r'[^a-z0-9]+', '-', str(text).lower()).strip('-')[:60]


def schedule_post(args):
    """Put one reviewed video into the next free two-hour release slot.

    YouTube uploads immediately as private with `publishAt`, so the platform
    makes it public on time even if this machine is asleep. Instagram has no
    native schedule, so its slot waits in the ledger for `run-due`.
    """
    if not args.authorized:
        raise ValueError('Pass --authorized only when the current user request approves publication')
    item = target(args)
    platforms = ('youtube', 'instagram') if args.platform == 'both' else (args.platform,)
    for platform in platforms:
        reviewed(item, platform)
    at = datetime.now(timezone.utc)
    slot = publish_schedule.parse(args.at) if args.at else publish_schedule.next_slot(at)
    if slot < at + publish_schedule.MINIMUM_LEAD:
        raise ValueError('A slot needs to be at least 10 minutes away so YouTube can schedule it; '
                         'the next free slot is ' + local_time(publish_schedule.next_slot(at)))
    target_ref = ({'episode': args.episode} if item['kind'] == 'episode'
                  else {'batch': args.batch, 'clip': args.clip})
    label = (args.episode if item['kind'] == 'episode'
             else f'{args.batch}/{args.clip}')
    stamp = slot.strftime('%Y%m%dT%H%M%SZ')
    rows = []
    for platform in platforms:
        rows.append({'id': f'{stamp}-{platform}-{slug(label)}', 'run_at': publish_schedule.iso(slot),
                     'platform': platform, 'kind': item['kind'], 'target': target_ref,
                     'label': label, 'status': 'queued', 'attempts': 0, 'created_at': now()})
    data = publish_schedule.load()
    for row in rows:
        publish_schedule.validate(row, data)
    uploaded = None
    for row in rows:
        if row['platform'] != 'youtube':
            continue
        upload = argparse.Namespace(episode=args.episode, batch=args.batch, clip=args.clip,
                                    publish_at=publish_schedule.iso(slot), privacy='private',
                                    no_notify=args.no_notify, authorized=True)
        uploaded = youtube_upload(upload)
        row.update(status='scheduled', url=uploaded['url'], video_id=uploaded['video_id'],
                   publish_at=publish_schedule.iso(slot))
    try:
        publish_schedule.add_many(rows)
    except Exception as error:
        if uploaded:
            # The platform already holds the video; never lose that fact just
            # because the ledger write failed.
            orphan = ROOT / 'data' / 'unrecorded-uploads.json'
            prior = read(orphan) if orphan.exists() else {'version': 1, 'entries': []}
            prior.setdefault('entries', []).append({
                'url': uploaded['url'], 'video_id': uploaded['video_id'], 'label': label,
                'publish_at': publish_schedule.iso(slot),
                'error': type(error).__name__ + ': ' + str(error), 'recorded_at': now()})
            write(orphan, prior)
            raise ValueError('YouTube accepted ' + uploaded['url'] + ' for '
                             + publish_schedule.iso(slot) + ' but the release queue rejected the slot ('
                             + str(error) + '). The upload is already scheduled and was logged in '
                             + str(orphan) + '; queue it before that time passes.') from error
        raise
    for row in rows:
        print(f'Scheduled {row["platform"]} for {local_time(row["run_at"])} ({row["label"]})',
              file=sys.stderr, flush=True)
    return {'slot': publish_schedule.iso(slot), 'slot_local': local_time(slot),
            'youtube': uploaded, 'entries': rows}


def schedule_status(args):
    view = publish_schedule.describe()
    view['entries'] = [{**entry, 'run_at_local': local_time(entry['run_at'])}
                       for entry in publish_schedule.entries()]
    worker = ROOT / 'data' / 'publish-worker.status.json'
    if worker.exists():
        status = read(worker)
        status['heartbeat_local'] = local_time(status['heartbeat_at'])
        view['worker'] = status
    return view


def run_due(args):
    """Publish queued Instagram slots whose time has arrived, one at a time."""
    at = datetime.now(timezone.utc)
    with top5_engine.lock('publish'):
        rows = publish_schedule.due(at)
        if args.dry_run:
            return {'at': now(), 'due': rows}
        results = []
        for entry in rows:
            publish_schedule.mark(entry['id'], status='publishing', started_at=now())
            ref = entry['target']
            queued = argparse.Namespace(episode=ref.get('episode'), batch=ref.get('batch'),
                                        clip=ref.get('clip'), video_url=None, wait=900,
                                        authorized=True, from_queue=True)
            try:
                result = instagram_publish(queued)
            except Exception as error:
                publish_schedule.mark(entry['id'], status='failed',
                                      error=type(error).__name__ + ': ' + str(error))
                results.append({'id': entry['id'], 'status': 'failed', 'error': str(error)})
                print(f'Instagram slot {entry["id"]} failed: {error}', file=sys.stderr, flush=True)
                continue
            publish_schedule.mark(entry['id'], status='published', url=result['url'],
                                  published_at=now(), error=None)
            results.append({'id': entry['id'], 'status': 'published', 'url': result['url']})
            print(f'Instagram slot {entry["id"]} published {result["url"]}', file=sys.stderr, flush=True)
        return {'at': now(), 'results': results}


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
        media = client.find_media(published_instagram)
        values = client.insights(media['id'])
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
        if state.get('status') not in ('ready', 'publishing'):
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
        detail = {'ready': not issues, 'issues': issues, 'status': status}
        if platform == 'instagram' and export.is_file():
            info = delivery.probe(export)
            detail['delivery'] = ({'variant': True, 'reason': delivery.reason(info)}
                                  if delivery.needs_variant(info) else {'variant': False})
        platforms[platform] = detail
    return {'target': item['kind'], 'export_sha256': sha, 'platforms': platforms}


def instagram_login(args):
    expected = args.username or settings()['instagram']['handle']
    result = instagram_auth.login(args.file, expected)
    saved = instagram_auth.save(result)
    return {'saved': str(saved),
            'account': {'id': result['id'], 'username': result.get('username')},
            'expires_at': result.get('expires_at'),
            'note': 'Delete the setup file now; the token is stored in secrets/social.json.'}


def instagram_refresh(args):
    return instagram_auth.refresh()


def youtube_login(args):
    expected = args.channel or settings()['youtube'].get('channel_id')
    result = google_auth.authorize(args.client, expected_channel=expected, timeout=args.timeout)
    return {'saved': result['saved'],
            'channel': {key: result['channel'].get(key) for key in ('id', 'title', 'handle')}}


def doctor(args):
    result = {'credentials': credentials.presence(), 'path': str(credentials.path())}
    try:
        expiry = (credentials.load().get('instagram') or {}).get('token_expires_at')
        if expiry:
            left = (datetime.fromisoformat(expiry) - datetime.now(timezone.utc)).total_seconds() / 86400
            result['instagram_token_days_left'] = round(left, 1)
    except (ValueError, TypeError):
        pass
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

    rc = sub.add_parser('reconcile', help='Match a manual upload on the channel to this receipt')
    rc.add_argument('--episode')
    rc.add_argument('--batch')
    rc.add_argument('--clip')
    rc.add_argument('--apply', action='store_true')

    il = sub.add_parser('instagram-login', help='Exchange a short-lived Meta token for a 60-day token')
    il.add_argument('--file', required=True, help='JSON with app_id, app_secret and short_token')
    il.add_argument('--username', help='Expected Instagram handle (defaults to top5/settings.json)')
    sub.add_parser('instagram-refresh', help='Extend the stored 60-day token')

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
    i.add_argument('--video-url',
                   help='Optional public HTTPS URL; default uploads the reviewed local export')
    i.add_argument('--wait', type=int, default=900)
    i.add_argument('--authorized', action='store_true')

    s = sub.add_parser('schedule', help='Queue one reviewed video into the next two-hour slot')
    s.add_argument('--episode')
    s.add_argument('--batch')
    s.add_argument('--clip')
    s.add_argument('--at', help='ISO 8601 with offset; default is the next free slot')
    s.add_argument('--platform', choices=('both', 'youtube', 'instagram'), default='both')
    s.add_argument('--no-notify', action='store_true')
    s.add_argument('--authorized', action='store_true')
    sub.add_parser('schedule-status', help='Show the release queue and the local worker heartbeat')
    rd = sub.add_parser('run-due', help='Publish Instagram slots whose time has arrived')
    rd.add_argument('--dry-run', action='store_true')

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
        if args.command == 'reconcile':
            print(json.dumps(reconcile(args), ensure_ascii=False, indent=2)); return
        if args.command == 'instagram-login':
            print(json.dumps(instagram_login(args), ensure_ascii=False, indent=2)); return
        if args.command == 'instagram-refresh':
            print(json.dumps(instagram_refresh(args), ensure_ascii=False, indent=2)); return
        if args.command == 'schedule':
            print(json.dumps(schedule_post(args), ensure_ascii=False, indent=2)); return
        if args.command == 'schedule-status':
            print(json.dumps(schedule_status(args), ensure_ascii=False, indent=2)); return
        if args.command == 'run-due':
            print(json.dumps(run_due(args), ensure_ascii=False, indent=2)); return
        result = (youtube_upload(args) if args.command == 'youtube-upload'
                  else instagram_publish(args) if args.command == 'instagram-publish'
                  else sample(args) if args.command == 'sample' else report(args))
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except ValueError as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        raise SystemExit(2)


if __name__ == '__main__':
    main()

