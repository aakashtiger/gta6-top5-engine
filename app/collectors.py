"""Public-source discovery. A denied source is reported, never bypassed."""
import concurrent.futures
import hashlib
import html
import re
import json
import subprocess
import sys
import os
from traction import metrics, number
from datetime import datetime, timezone
from urllib.parse import urljoin

import feedparser
import requests
from bs4 import BeautifulSoup

UA = 'AAKASHTIGER-GTA6-Research/1.0 (public feed reader)'
RELEVANT = re.compile(r'\b(gta\s*(6|vi)|grand theft auto\s*(6|vi)|leonida|lucia caminos|jason duval)\b', re.I)

def now():
    return datetime.now(timezone.utc).isoformat()

def get(url):
    r = requests.get(url, headers={'User-Agent': UA}, timeout=(8, 18))
    r.raise_for_status()
    return r

def date(value):
    if not value:
        return None
    try:
        from email.utils import parsedate_to_datetime
        return parsedate_to_datetime(value).astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError):
        try:
            return datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(timezone.utc).isoformat()
        except (ValueError, TypeError):
            return None

def item(source, title, url, published, summary='', **extra):
    return {'id': hashlib.sha256(url.encode()).hexdigest()[:20], 'source_id': source['id'],
            'platform': source['kind'], 'creator': source['name'], 'official': bool(source.get('official')),
            'title': html.unescape(title).strip(), 'url': url, 'published_at': published,
            'fetched_at': now(), 'summary': BeautifulSoup(summary, 'html.parser').get_text(' ', strip=True)[:3000], **extra}

def rss(source, url):
    response = get(url)
    feed = feedparser.parse(response.content)
    if not feed.entries:
        raise ValueError('No readable entries returned; source may be unavailable')
    result = []
    for entry in feed.entries[:20]:
        published = None
        parsed = entry.get('published_parsed') or entry.get('updated_parsed')
        if parsed:
            import calendar
            published = datetime.fromtimestamp(calendar.timegm(parsed), timezone.utc).isoformat()
        summary = entry.get('summary', '')
        if entry.get('media_description'):
            summary += '\n' + entry.media_description
        statistics=entry.get('media_statistics') or {}
        if isinstance(statistics,list):statistics=statistics[0] if statistics else {}
        counts=metrics(views=statistics.get('views') if isinstance(statistics,dict) else None,source='YouTube public RSS' if source['kind']=='youtube' else 'public RSS')
        result.append(item(source, entry.get('title', ''), entry.get('link', ''), published, summary,metrics=counts))
    return result

def collect_one(source):
    try:
        kind = source['kind']
        if kind == 'youtube':
            channel = source.get('channel_id')
            if not channel:
                text = get('https://www.youtube.com/@' + source['handle']).text
                match = re.search(r'"(?:externalId|channelId)"\s*:\s*"(UC[\w-]{22})"', text)
                if not match:
                    raise ValueError('Could not resolve public channel ID')
                channel = match.group(1)
            rows = rss(source, 'https://www.youtube.com/feeds/videos.xml?channel_id=' + channel)
        elif kind == 'youtube_search':
            import yt_dlp
            options={'quiet':True,'no_warnings':True,'extract_flat':True,'socket_timeout':12,'retries':0,'extractor_retries':0,'playlistend':12}
            with yt_dlp.YoutubeDL(options) as loader:
                listing=loader.extract_info('ytsearch12:'+source['query'],download=False)
            rows=[]
            channels=set()
            for entry in listing.get('entries',[]):
                if not entry:continue
                timestamp=entry.get('timestamp') or entry.get('release_timestamp')
                published=datetime.fromtimestamp(timestamp,timezone.utc).isoformat() if timestamp else None
                # Search order is relevance, not recency. Undated results remain leads;
                # they must acquire an actual publication timestamp before production.
                title=entry.get('title','')
                if re.search(r'\b(leak|leaked|concept|fan.?made|AI.?generated)\b',title,re.I):continue
                record=item(source,title,entry.get('url') or 'https://www.youtube.com/watch?v='+entry['id'],published,entry.get('description',''))
                record['creator']=entry.get('channel') or entry.get('uploader') or source['name']
                record['platform']='youtube'
                record['metrics']=metrics(views=entry.get('view_count'),likes=entry.get('like_count'),comments=entry.get('comment_count'),source='yt-dlp public search')
                rows.append(record)
                channel=entry.get('channel_id')
                if channel and re.fullmatch(r'UC[\w-]{22}',channel) and channel not in channels and len(channels)<4:
                    channels.add(channel)
                    creator_source={**source,'name':record['creator'],'kind':'youtube'}
                    try:
                        rows.extend(rss(creator_source,'https://www.youtube.com/feeds/videos.xml?channel_id='+channel)[:8])
                    except Exception:
                        pass # The discovery lead remains; its creator feed was unavailable.
        elif kind == 'rss':
            rows = rss(source, source['url'])
        elif kind == 'reddit':
            from reddit_adapter import collect as reddit_collect
            rows = reddit_collect(source)
        elif kind == 'instagram':
            # No login cookies, internal endpoints, or challenge workarounds.
            import instaloader
            loader = instaloader.Instaloader(max_connection_attempts=1, request_timeout=12, quiet=True)
            profile = instaloader.Profile.from_username(loader.context, source['username'])
            rows = []
            for post in profile.get_posts():
                try:views=post.video_view_count if post.is_video else None
                except Exception:views=None
                counts=metrics(views=views,likes=post.likes,comments=post.comments,source='Instaloader public post')
                rows.append(item(source, (post.caption or '')[:160], 'https://www.instagram.com/p/' + post.shortcode + '/',
                                 post.date_utc.replace(tzinfo=timezone.utc).isoformat(), post.caption or '', is_video=post.is_video,metrics=counts))
                if len(rows) == 6:
                    break
        elif kind == 'web':
            soup = BeautifulSoup(get(source['url']).text, 'html.parser')
            rows, visited = [], set()
            for link in soup.select('a[href]'):
                href = urljoin(source['url'], link['href'])
                if '/newswire/article/' not in href or href in visited:
                    continue
                visited.add(href)
                title = link.get_text(' ', strip=True)
                if not title or len(title) < 10:
                    continue
                parent = link.parent
                time_el = parent.find('time') if parent else None
                published = date(time_el.get('datetime')) if time_el else None
                rows.append(item(source, title, href, published, title))
                if len(rows) >= 12:
                    break
            # Reference material is retained, but fetched_at is NEVER treated as publication time.
            if not rows:
                for el in soup(['script', 'style', 'nav', 'footer']):
                    el.decompose()
                title = soup.title.get_text() if soup.title else source['name']
                rows = [item(source, title, source['url'], None, soup.get_text(' ', strip=True)[:6000], reference_only=True)]
        else:
            raise ValueError('Unknown collector: ' + kind)
        rows = [x for x in rows if RELEVANT.search(x['title'] + ' ' + x['summary'])]
        return rows, {'source_id': source['id'], 'name': source['name'], 'state': 'ok', 'count': len(rows), 'checked_at': now()}
    except Exception as exc:
        # Never print credentials, request headers or full authenticated URLs.
        return [], {'source_id': source['id'], 'name': source['name'], 'state': 'blocked',
                    'count': 0, 'checked_at': now(), 'error': str(exc)[:350]}

def isolated(source):
    try:
        result = subprocess.run([sys.executable, str(__file__), json.dumps(source)],
                                capture_output=True, text=True, encoding='utf-8', errors='replace',timeout=65,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        line = next((x for x in reversed(result.stdout.splitlines()) if x.startswith('RESULT:')),None)
        if not line:
            raise ValueError('Collector did not return a result')
        rows,status = json.loads(line[7:])
        return rows,status
    except Exception as exc:
        return [],{'source_id':source['id'],'name':source['name'],'state':'blocked','count':0,'checked_at':now(),
                   'error':'Source timeout or unavailable: '+str(exc).split('Command')[0][:180]}

def collect(sources, log=print):
    rows, statuses = [], []
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        pending = {pool.submit(isolated, s): s for s in sources if s.get('enabled', True)}
        for future in concurrent.futures.as_completed(pending):
            items, status = future.result()
            rows.extend(items)
            statuses.append(status)
            log(f'{status["name"]}: {status["state"]}, {len(items)} relevant items')
    return rows, statuses

if __name__=='__main__':
    print('RESULT:'+json.dumps(collect_one(json.loads(sys.argv[1]))),flush=True)
