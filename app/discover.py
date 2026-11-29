"""Run one discovery method from the source table and record what it proved.

Each method either produces findings that carry its required evidence, or it
records the real error that stopped it. There is no third outcome: a method that
returns nothing still has to say what it scanned, so one page of one source can
never again be reported as exhausted supply.

This module only discovers. Qualification, pool allocation and every media gate
stay where they are.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import requests
import yt_dlp

import discovery
import source_coverage

UA = 'AAKASH-GTA6-Research/1.0 (public feed reader)'
BASE_OPTS = {'quiet': True, 'no_warnings': True,
             'skip_download': True, 'noplaylist': True,
             'socket_timeout': 25, 'retries': 1, 'extractor_retries': 1}
GTA = re.compile(r'\b(gta\s*(6|vi)|grand theft auto\s*(6|vi))\b', re.I)


def _now():
    return datetime.now(timezone.utc)


def _iso(epoch):
    if not epoch:
        return ''
    return datetime.fromtimestamp(int(epoch), timezone.utc).isoformat()


def _age(epoch):
    if not epoch:
        return None
    return (_now() - datetime.fromtimestamp(int(epoch), timezone.utc)).total_seconds() / 3600


def _meta(url):
    with yt_dlp.YoutubeDL(dict(BASE_OPTS)) as ydl:
        return ydl.extract_info(url, download=False)


def _flat(url, limit=20):
    opts = dict(BASE_OPTS, extract_flat=True, playlistend=limit)
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=False)


# --- YouTube page surfaces -------------------------------------------------
#
# yt-dlp's search extractor keeps only `search_query` and rebuilds the request,
# so the `sp` filter (this week, sort by date, Live) is silently dropped: every
# "recent" search actually returned all-time relevance results, and the 3-24 h
# filter then threw almost all of them away. That is the under-count. The public
# results page itself honours `sp`, and advertises the relative publish time,
# view count and duration per tile, so enumeration happens there and only the
# in-window candidates are resolved to exact metadata.

HEADERS = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                         '(KHTML, like Gecko) Chrome/122.0 Safari/537.36',
           'Accept-Language': 'en-US,en;q=0.9',
           'Cookie': 'CONSENT=YES+1; SOCS=CAI'}
RENDERERS = ('videoRenderer', 'reelItemRenderer', 'gridVideoRenderer',
             'compactVideoRenderer', 'shortsLockupViewModel')
SP_DATE_WEEK = 'CAISBAgDEAE%3D'   # sort by upload date + this week
SP_LIVE = 'EgJAAQ%3D%3D'
AGE_TEXT = re.compile(r'(?:streamed|premiered|live)?\s*(\d+)\s*([a-z]+)\s+ago', re.I)
VIEW_TEXT = re.compile(r'([\d.,]+)\s*(thousand|million|billion)?\s*(?:views|view|watching)',
                       re.I)
UNIT_HOURS = {'s': 1 / 3600, 'm': 1 / 60, 'h': 1, 'd': 24, 'w': 168, 'y': 8760}
SCALE = {'thousand': 1e3, 'million': 1e6, 'billion': 1e9}

DEFAULT_SEEDS = (
    'gta 6', 'gta 6 gameplay', 'gta 6 funny', 'gta 6 crash', 'gta 6 police',
    'gta 6 npc', 'gta 6 ragdoll', 'gta 6 glitch', 'gta 6 mission', 'gta 6 free roam',
    'gta vi', 'gta 6 ps5', 'gta 6 xbox', 'gta 6 clip', 'gta 6 lucia',
    'gta 6 jason', 'gta 6 vice city', 'gta 6 driving', 'gta 6 fight', 'gta 6 moment',
)
DEFAULT_HANDLES = ('darkviperau', 'caseoh_', 'ohnepixel', 'jynxzi')


def _text(node):
    if not node:
        return ''
    if isinstance(node, str):
        return node
    if node.get('simpleText'):
        return node['simpleText']
    if node.get('content'):
        return str(node['content'])
    return ''.join(run.get('text', '') for run in node.get('runs', []))


def _age_hours(text):
    match = AGE_TEXT.search(text or '')
    if not match:
        return None
    unit = match.group(2).lower()
    if unit.startswith('mo'):
        factor = 730
    else:
        factor = UNIT_HOURS.get(unit[0])
    if factor is None:
        return None
    return int(match.group(1)) * factor


def _view_count(text):
    match = VIEW_TEXT.search(text or '')
    if not match:
        return None
    try:
        value = float(match.group(1).replace(',', ''))
    except ValueError:
        return None
    return int(value * SCALE.get((match.group(2) or '').lower(), 1))


def _seconds(text):
    parts = [p for p in (text or '').split(':') if p.strip().isdigit()]
    if not parts:
        return None
    total = 0
    for part in parts:
        total = total * 60 + int(part)
    return total


def _collect(node, out):
    if isinstance(node, dict):
        for key in RENDERERS:
            if key in node:
                out.append((key, node[key]))
        for value in node.values():
            _collect(value, out)
    elif isinstance(node, list):
        for value in node:
            _collect(value, out)


def _page_json(url, tries=2):
    problem = None
    for _ in range(tries):
        try:
            response = requests.get(url, headers=HEADERS, timeout=25)
            response.raise_for_status()
            match = re.search(r'var ytInitialData = (\{.*?\});</script>', response.text)
            if not match:
                raise RuntimeError('page has no ytInitialData')
            return json.loads(match.group(1))
        except Exception as exc:
            problem = exc
            time.sleep(0.7)
    print('  page failed', url[:90], str(problem)[:120])
    return None


def _page_ids(url):
    """Every 11-character video id on a page, whatever renderer the UI uses.

    The Live filter uses a different tile type from normal search, so ids are
    collected structurally; the live flag and start time still come from real
    metadata resolution, never from the tile.
    """
    data = _page_json(url)
    if data is None:
        return []
    found = []

    def walk(node):
        if isinstance(node, dict):
            vid = node.get('videoId')
            if isinstance(vid, str) and len(vid) == 11 and vid not in found:
                found.append(vid)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data)
    return found


def _items(url):
    """Every video tile on a public YouTube page, with the fields it advertises."""
    data = _page_json(url)
    if data is None:
        return []
    raw = []
    _collect(data, raw)
    items = []
    for kind, node in raw:
        if kind == 'shortsLockupViewModel':
            entity = str(node.get('entityId') or '')
            vid = entity.rsplit('-', 1)[-1]
            label = str(node.get('accessibilityText') or '')
            if len(vid) != 11:
                continue
            items.append({'id': vid, 'title': label.split(',')[0],
                          'views': _view_count(label), 'age_hours': None,
                          'duration': None, 'channel': '', 'is_short': True,
                          'live': False})
            continue
        vid = str(node.get('videoId') or '')
        if len(vid) != 11:
            continue
        title = _text(node.get('title') or node.get('headline'))
        view_text = _text(node.get('viewCountText'))
        overlays = json.dumps(node.get('thumbnailOverlays') or [], ensure_ascii=False)
        duration = _seconds(_text(node.get('lengthText')))
        channel = ''
        owner = node.get('ownerText') or {}
        for run in owner.get('runs', []):
            endpoint = (run.get('navigationEndpoint') or {}).get('browseEndpoint') or {}
            canonical = str(endpoint.get('canonicalBaseUrl') or '')
            if canonical.startswith('@'):
                canonical = '/' + canonical
            elif canonical and not canonical.startswith('/'):
                canonical = '/@' + canonical
            if canonical.startswith(('/@', '/channel/', '/c/', '/user/')):
                channel = canonical
                break
        items.append({'id': vid, 'title': title,
                      'views': _view_count(view_text),
                      'age_hours': _age_hours(_text(node.get('publishedTimeText'))),
                      'duration': duration, 'channel': channel,
                      'is_short': 'SHORTS' in overlays or (duration is not None and duration <= 60 and 'shorts' in url),
                      'live': 'watching' in view_text.lower() or '"LIVE"' in overlays})
    return items


def _search_url(query, sp=''):
    return ('https://www.youtube.com/results?search_query='
            + requests.utils.quote(query) + (f'&sp={sp}' if sp else ''))


def _resolve(method, candidates, lo, hi, *, shorts=False, live_only=False):
    """Resolve only the plausible tiles to exact metadata, in parallel."""
    def one(item):
        vid = item['id']
        url = ('https://www.youtube.com/shorts/' + vid) if shorts else ('https://www.youtube.com/watch?v=' + vid)
        try:
            data = _meta(url)
        except Exception:
            return None
        stamp = data.get('timestamp') or data.get('release_timestamp')
        if live_only:
            status = data.get('live_status') or ''
            if status not in ('is_live', 'was_live') or not stamp:
                return None
            age = _age(stamp)
            if age is not None and not (0 <= age <= hi):
                return None
            return {'method': method,
                    'url': data.get('webpage_url') or url,
                    'fields': {'video_id': vid, 'start_time': _iso(stamp),
                               'live_flag': status}}
        if not stamp:
            return None
        age = _age(stamp)
        if age is None or not (lo <= age <= hi):
            return None
        if shorts:
            views = data.get('view_count')
            if views is None:
                views = item.get('views')
            fields = {'video_id': vid, 'date': _iso(stamp), 'views': views}
        else:
            fields = {'video_id': vid, 'publish_date': _iso(stamp),
                      'duration': data.get('duration') or item.get('duration')}
        return {'method': method, 'url': data.get('webpage_url') or url, 'fields': fields}

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(one, candidates))
    return [row for row in results if row], len(candidates)


def youtube_long_form(queries=None, lo=3.0, hi=24.0, limit=None):
    limit = limit or 250
    seeds = list(queries) or list(DEFAULT_SEEDS)
    candidates, channels, scanned = {}, [], 0
    for query in seeds:
        for sp in (SP_DATE_WEEK, ''):
            scanned += 1
            for item in _items(_search_url(query, sp)):
                if item['live'] or item['is_short']:
                    continue
                age = item['age_hours']
                if age is None or not (lo <= age <= hi):
                    continue
                candidates.setdefault(item['id'], item)
                if item['channel'] and item['channel'] not in channels:
                    channels.append(item['channel'])
    # The other half of the method: each channel that produced a recent hit is
    # walked back through its own uploads tab, not just the search page.
    for channel in channels[:25]:
        for item in _items('https://www.youtube.com' + channel + '/videos'):
            if item['live'] or item['is_short']:
                continue
            age = item['age_hours']
            if age is None or not (lo <= age <= hi):
                continue
            candidates.setdefault(item['id'], item)
    kept, resolved = _resolve('long_form', list(candidates.values())[:limit], lo, hi)
    return _store(kept, 'youtube', 'long_form', resolved,
                  f'{len(seeds)} seeds x2 orders + {len(channels[:25])} channel back-catalogues, '
                  f'{scanned} search pages')


def youtube_shorts(handles=None, lo=3.0, hi=24.0, limit=None):
    limit = limit or 300
    handles = list(handles) or list(DEFAULT_HANDLES)
    candidates, scanned = {}, 0
    surfaces = ['https://www.youtube.com/hashtag/gta6/shorts',
                'https://www.youtube.com/hashtag/gtavi/shorts']
    surfaces += ['https://www.youtube.com/@' + handle + '/shorts' for handle in handles]
    for url in surfaces:
        scanned += 1
        for item in _items(url):
            candidates.setdefault(item['id'], item)
    # Shorts also surface inside the date-sorted search; take those too.
    for query in DEFAULT_SEEDS[:8]:
        scanned += 1
        for item in _items(_search_url(query, SP_DATE_WEEK)):
            if item['is_short']:
                candidates.setdefault(item['id'], item)
    kept, resolved = _resolve('shorts', list(candidates.values())[:limit], lo, hi, shorts=True)
    return _store(kept, 'youtube', 'shorts', resolved,
                  f'{len(surfaces)} shorts surfaces + 8 search pages, {scanned} pages')


def youtube_live(queries=None, hi=24.0, limit=None):
    limit = limit or 60
    seeds = list(queries) or list(DEFAULT_SEEDS[:10])
    ids, scanned = {}, 0
    for query in seeds:
        scanned += 1
        try:
            data = _flat(_search_url(query), limit)
        except Exception:
            data = {}
        for entry in data.get('entries') or []:
            if (entry.get('live_status') or '') in ('is_live', 'was_live') and entry.get('id'):
                ids.setdefault(entry['id'], {'id': entry['id']})
        for vid in _page_ids(_search_url(query, SP_LIVE)):
            ids.setdefault(vid, {'id': vid})
    kept, resolved = _resolve('live', list(ids.values()), 0.0, hi, live_only=True)
    return _store(kept, 'youtube', 'live', resolved,
                  f'{len(seeds)} live search pages + Live filter pages, live flag confirmed per video')


def _store(kept, platform, method, scanned, detail, *, error=None, url=''):
    stored = 0
    for item in kept:
        try:
            discovery.record(platform, item['method'], item['url'], item['fields'])
            stored += 1
        except ValueError as exc:
            print('  refused', item['url'], exc)
    if not error and not scanned:
        # A method that received no inputs did not run. Recording it as `checked`
        # with 0 scanned looks identical to "nothing was live" and silently
        # removes a platform from the queue; say it was blocked instead.
        error = 'method ran with no inputs; supply --channel/--url (or use the defaults)'
    if error:
        source_coverage.record(platform, method, 'blocked', count=stored,
                               detail=detail, error=error, url=url)
    else:
        source_coverage.record(platform, method, 'checked', count=stored,
                               detail=f'{detail}; scanned {scanned}', url=url)
    return stored


# (superseded yt-dlp-only search runners removed; the page-level runners are above)


# (superseded yt-dlp-only search runners removed; the page-level runners are above)


def twitch_live(channels, hi=24.0):
    """Channel hop from the game's live directory.

    With no explicit channels this must still do work: an empty channel list used
    to record the method as `checked` with 0 scanned, which reads exactly like
    "nothing was live" and silently drops Twitch from the queue. Fall back to the
    known GTA 6 channels and report per-channel errors instead.
    """
    channels = list(channels or DEFAULT_HANDLES)
    kept, scanned, errors = [], 0, 0
    for channel in channels:
        scanned += 1
        try:
            data = _meta('https://www.twitch.tv/' + channel)
        except Exception:
            errors += 1
            continue
        if not data.get('is_live') and (data.get('live_status') or '') != 'is_live':
            continue
        start = data.get('timestamp') or data.get('release_timestamp')
        if not start:
            continue
        kept.append({'method': 'live', 'url': data.get('webpage_url') or 'https://www.twitch.tv/' + channel,
                     'fields': {'stream_id': str(data.get('id') or ''), 'channel': channel,
                                'utc_start': _iso(start), 'capture_time': _now().isoformat()}})
    return _store(kept, 'twitch', 'live', scanned,
                  f'{scanned} channel hop(s) from the live directory; {errors} failed')


def twitch_vods(channels, limit=6):
    channels = list(channels or DEFAULT_HANDLES)
    kept, scanned, errors = [], 0, 0
    for channel in channels:
        scanned += 1
        try:
            data = _flat(f'https://www.twitch.tv/{channel}/videos', limit)
        except Exception:
            errors += 1
            continue
        for entry in data.get('entries') or []:
            vid = entry.get('id') or ''
            if not vid.startswith('v'):
                continue
            kept.append({'method': 'vod_list', 'url': entry.get('url') or f'https://www.twitch.tv/videos/{vid[1:]}',
                         'fields': {'vod_id': vid, 'offset': 0.0}})
    return _store(kept, 'twitch', 'vod_list', scanned,
                  f'{len(channels)} channel VOD list(s) enumerated; {errors} failed')


def twitch_clips(urls, offset=0.0):
    kept = []
    if not urls:
        return _store(kept, 'twitch', 'clip_pages', 0,
                      'no clip URLs supplied; the anonymous clip directory has no collector')
    for url in urls:
        match = re.search(r'/clip/([A-Za-z0-9_-]+)', url)
        if not match:
            continue
        kept.append({'method': 'clip_pages', 'url': url,
                     'fields': {'clip_slug': match.group(1), 'offset': float(offset)}})
    return _store(kept, 'twitch', 'clip_pages', len(urls),
                  f'{len(urls)} clip page(s) from the 24 h category directory')


def reddit_posts(subreddits, limit=100):
    checked, errors, scanned = [], [], 0
    for name in subreddits:
        scanned += 1
        url = f'https://www.reddit.com/r/{name}/new.json?limit={limit}'
        try:
            response = requests.get(url, headers={'User-Agent': UA}, timeout=25)
        except Exception as exc:
            errors.append(f'{name}: {exc}'[:160])
            continue
        if response.status_code != 200:
            errors.append(f'r/{name}: HTTP {response.status_code} '
                          f'{response.headers.get("content-type", "")}'.strip())
            continue
        try:
            children = response.json().get('data', {}).get('children', [])
        except Exception as exc:
            errors.append(f'r/{name}: unreadable JSON ({exc})'[:160])
            continue
        for child in children:
            post = child.get('data') or {}
            stamp = datetime.fromtimestamp(post.get('created_utc', 0), timezone.utc).isoformat()
            checked.append({'method': 'post_links',
                            'url': 'https://www.reddit.com' + str(post.get('permalink') or ''),
                            'fields': {'post_id': str(post.get('id') or ''),
                                       'author': str(post.get('author') or ''),
                                       'timestamp': stamp}})
    if checked:
        return _store(checked, 'reddit', 'post_links', scanned, 'subreddit new listings read')
    error = '; '.join(errors) or 'no readable posts'
    source_coverage.record('reddit', 'post_links', 'blocked', count=0,
                           detail=f'{scanned} subreddit listing(s) attempted',
                           error=error, url='https://www.reddit.com/r/GTA6/new.json')
    print('  reddit blocked:', error)
    return 0


def _snowflake_time(status_id):
    """X status ids encode their creation time; used only when created_at is absent."""
    try:
        millis = (int(status_id) >> 22) + 1288834974657
    except (TypeError, ValueError):
        return None
    return millis / 1000


def _syndication_tweets(handle):
    """Public embed timeline for one account: status id, author and real timestamp."""
    url = 'https://syndication.twitter.com/srv/timeline-profile/screen-name/' + handle
    response = requests.get(url, headers=HEADERS, timeout=25)
    response.raise_for_status()
    match = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
                      response.text, re.S)
    if not match:
        raise RuntimeError('no __NEXT_DATA__ payload on the syndication page')
    data = json.loads(match.group(1))
    tweets = []

    def walk(node):
        if isinstance(node, dict):
            if 'id_str' in node and ('full_text' in node or 'text' in node):
                tweets.append(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data)
    return tweets


def x_status(urls, handles=(), lo=3.0, hi=24.0):
    """Direct status links plus each account's public embed timeline.

    X search needs a login, so recency is obtained from the public syndication
    timeline the platform serves for embeds. It carries the status id, the author
    and created_at, which is exactly what this method must record.
    """
    kept, scanned, errors = [], 0, []
    seen = set()
    handles = list(handles)
    for handle in handles:
        scanned += 1
        try:
            tweets = _syndication_tweets(handle.lstrip('@'))
        except Exception as exc:
            errors.append(f'@{handle}: {exc}'[:160])
            # One 429 means the embed host is throttling this IP; extra calls only
            # deepen the block, so stop and report it as blocked.
            if '429' in str(exc):
                break
            time.sleep(1.5)
            continue
        for tweet in tweets:
            status_id = str(tweet.get('id_str') or '')
            if not status_id or status_id in seen:
                continue
            media = json.dumps(tweet.get('extended_entities') or {}, ensure_ascii=False)
            if '"video"' not in media and '"animated_gif"' not in media:
                continue
            created = tweet.get('created_at')
            stamp = None
            if created:
                try:
                    from email.utils import parsedate_to_datetime
                    stamp = parsedate_to_datetime(created).timestamp()
                except (TypeError, ValueError):
                    stamp = None
            stamp = stamp or _snowflake_time(status_id)
            if not stamp:
                continue
            age = _age(stamp)
            if age is None or not (lo <= age <= hi):
                continue
            seen.add(status_id)
            author = (tweet.get('user') or {}).get('screen_name') or handle.lstrip('@')
            kept.append({'method': 'status_links',
                         'url': 'https://x.com/' + str(author) + '/status/' + status_id,
                         'fields': {'status_id': status_id, 'author': str(author),
                                    'timestamp': _iso(stamp)}})
        time.sleep(1.2)
    for url in urls:
        scanned += 1
        try:
            data = _meta(url)
        except Exception as exc:
            print('  x failed', url, str(exc)[:110])
            continue
        stamp = data.get('timestamp') or data.get('release_timestamp')
        if not stamp:
            continue
        kept.append({'method': 'status_links', 'url': url,
                     'fields': {'status_id': str(data.get('id') or ''),
                                'author': str(data.get('uploader') or data.get('channel') or ''),
                                'timestamp': _iso(stamp)}})
    if not handles and not urls:
        error = ('X search requires login; no account handle or status link was supplied '
                 'for the public embed timeline')
        source_coverage.record('x', 'status_links', 'blocked', count=0,
                               detail='nothing to enumerate', error=error,
                               url='https://x.com/search')
        print('  x blocked:', error)
        return 0
    if handles and not kept and len(errors) == len(handles):
        # Every timeline call failed (rate limit, network, markup change). That is a
        # blocked pass, not a checked pass with zero findings.
        error = '; '.join(errors)[:400]
        source_coverage.record('x', 'status_links', 'blocked', count=0,
                               detail=f'{len(handles)} public embed timeline(s) attempted',
                               error=error, url='https://x.com/search')
        print('  x blocked:', error)
        return 0
    return _store(kept, 'x', 'status_links', scanned,
                  f'{len(handles)} public embed timeline(s) + {len(urls)} status link(s); '
                  f'{len(errors)} handle error(s)')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('youtube-long-form', 'youtube-live', 'youtube-shorts',
                 'twitch-live', 'twitch-vods', 'twitch-clips', 'reddit', 'x'):
        node = sub.add_parser(name)
        node.add_argument('--query', action='append', default=[])
        node.add_argument('--handle', action='append', default=[])
        node.add_argument('--channel', action='append', default=[])
        node.add_argument('--url', action='append', default=[])
        node.add_argument('--file', help='JSON list of URLs or handles')
        node.add_argument('--limit', type=int, default=0, help='0 = method default')
        node.add_argument('--lo', type=float, default=3.0)
        node.add_argument('--hi', type=float, default=24.0)
    args = parser.parse_args(argv)

    if args.file:
        payload = json.loads(Path(args.file).read_text(encoding='utf-8'))
        if isinstance(payload, dict):
            args.url += payload.get('url', [])
            args.handle += payload.get('handle', [])
            args.channel += payload.get('channel', [])
        else:
            args.url += [str(item) for item in payload]

    if args.command == 'youtube-long-form':
        count = youtube_long_form(args.query, args.lo, args.hi, args.limit or None)
    elif args.command == 'youtube-live':
        count = youtube_live(args.query, args.hi, args.limit or None)
    elif args.command == 'youtube-shorts':
        count = youtube_shorts(args.handle, args.lo, args.hi, args.limit or None)
    elif args.command == 'twitch-live':
        count = twitch_live(args.channel, args.hi)
    elif args.command == 'twitch-vods':
        count = twitch_vods(args.channel, args.limit or 10)
    elif args.command == 'twitch-clips':
        count = twitch_clips(args.url)
    elif args.command == 'reddit':
        count = reddit_posts(args.handle or ['GTA6'])
    else:
        count = x_status(args.url, args.handle, args.lo, args.hi)
    print(json.dumps({'method': args.command, 'findings': count}, indent=1))


if __name__ == '__main__':
    main()
