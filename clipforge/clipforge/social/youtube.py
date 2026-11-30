"""YouTube Data API v3 uploads plus Data/Analytics reads for our own channel.

Uploads use a resumable session so a dropped connection can continue where it
stopped. Scheduling is status.publishAt on a private video; YouTube makes it
public at the requested instant in the channel's time zone. Nothing here reads
a browser session: it needs an OAuth refresh token the user created themselves.
"""
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

from . import api

TOKEN_URL = 'https://oauth2.googleapis.com/token'
DATA = 'https://www.googleapis.com/youtube/v3'
UPLOAD = 'https://www.googleapis.com/upload/youtube/v3/videos'
ANALYTICS = 'https://youtubeanalytics.googleapis.com/v2/reports'
GAMING_CATEGORY = '20'
ANALYTICS_METRICS = ('views', 'estimatedMinutesWatched', 'averageViewDuration',
                     'averageViewPercentage', 'likes', 'comments', 'shares',
                     'subscribersGained')


def publish_at(value):
    """Normalise a scheduled time to the ISO form YouTube expects.

    An explicit UTC offset is mandatory: the channel publishes in Asia/Kolkata
    and a naive timestamp would silently mean UTC on Google's side.
    """
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        raise ValueError('publish-at must be ISO 8601, e.g. 2026-11-21T13:00:00+05:30') from None
    if moment.tzinfo is None:
        raise ValueError('publish-at needs an explicit UTC offset, e.g. +05:30')
    return moment.isoformat(timespec='seconds')


def day(value):
    return value.date().isoformat() if isinstance(value, datetime) else str(value)


class YouTube:
    def __init__(self, credentials):
        missing = [key for key in ('client_id', 'client_secret', 'refresh_token') if not credentials.get(key)]
        if missing:
            raise ValueError('YouTube credentials missing: ' + ', '.join(missing))
        self.credentials = credentials
        self._token = None
        self._expires = 0.0

    def access_token(self, force=False):
        if self._token and not force and time.time() < self._expires - 60:
            return self._token
        response = api.request('POST', TOKEN_URL, headers={
            'Content-Type': 'application/x-www-form-urlencoded',
        }, body=urlencode({
            'client_id': self.credentials['client_id'],
            'client_secret': self.credentials['client_secret'],
            'refresh_token': self.credentials['refresh_token'],
            'grant_type': 'refresh_token',
        }).encode())
        value = response.json()
        token = value.get('access_token')
        if not token:
            raise api.HttpError('Google did not return an access token; re-authorise the refresh token')
        self._token = token
        self._expires = time.time() + int(value.get('expires_in') or 3600)
        return token

    def headers(self):
        return {'Authorization': 'Bearer ' + self.access_token()}

    def channel(self):
        response = api.request('GET', DATA + '/channels?part=snippet,statistics&mine=true',
                               headers=self.headers())
        items = response.json().get('items') or []
        if not items:
            raise api.HttpError('The authorised account has no YouTube channel')
        item = items[0]
        snippet = item.get('snippet') or {}
        return {'id': item.get('id'), 'title': snippet.get('title'),
                'handle': snippet.get('customUrl'), 'statistics': item.get('statistics') or {}}

    def upload(self, path, title, description, tags=(), when=None, privacy='private',
               made_for_kids=False, notify=True, timeout=900, category_id=GAMING_CATEGORY, short=True):
        """Upload a reviewed export and return its id, URL and raw response."""
        when = publish_at(when)
        if when and privacy != 'private':
            raise ValueError('A scheduled upload must start private; YouTube makes it public at publishAt')
        path = Path(path)
        if not path.is_file() or not path.stat().st_size:
            raise ValueError('Upload file is missing or empty: ' + str(path))
        title = (title or '').strip()
        if not title:
            raise ValueError('YouTube needs a title')
        if len(title) > 100:
            raise ValueError('YouTube titles are limited to 100 characters')
        description = description or ''
        if len(description) > 5000:
            raise ValueError('YouTube descriptions are limited to 5000 characters')
        status = {'privacyStatus': privacy, 'selfDeclaredMadeForKids': bool(made_for_kids)}
        if when:
            status['publishAt'] = when
        metadata = {
            'snippet': {'title': title, 'description': description,
                        'tags': [str(tag).lstrip('#') for tag in tags if str(tag).strip()],
                        'categoryId': str(category_id)},
            'status': status,
        }
        query = '?uploadType=resumable&part=snippet,status' + ('&notifySubscribers=false' if not notify else '')
        size = path.stat().st_size
        started = api.request('POST', UPLOAD + query, headers={
            **self.headers(),
            'Content-Type': 'application/json; charset=UTF-8',
            'X-Upload-Content-Length': str(size),
            'X-Upload-Content-Type': 'video/mp4',
        }, json_body=metadata)
        location = started.headers.get('location')
        if not location:
            raise api.HttpError('YouTube did not return a resumable upload URL')
        offset = 0
        attempts = 0
        while True:
            attempts += 1
            if attempts > 20:
                raise api.HttpError('YouTube upload did not complete after 20 continuation attempts')
            with path.open('rb') as stream:
                stream.seek(offset)
                chunk = stream.read()
            response = api.request('PUT', location, headers={
                **self.headers(),
                'Content-Type': 'video/mp4',
                'Content-Length': str(len(chunk)),
                'Content-Range': f'bytes {offset}-{offset + len(chunk) - 1}/{size}' if chunk else f'bytes */{size}',
            }, body=chunk, expected=(200, 201, 308), timeout=timeout)
            if response.status in (200, 201):
                value = response.json()
                ident = value.get('id')
                if not ident:
                    raise api.HttpError('YouTube finished the upload without returning a video id', response.status)
                return {'id': ident, 'url': ('https://www.youtube.com/shorts/' if short else 'https://www.youtube.com/watch?v=') + ident, 'response': value,
                        'scheduled_for': when, 'privacy': privacy}
            progress = response.headers.get('range') or ''
            if '=' in progress and '-' in progress:
                offset = int(progress.split('=', 1)[1].split('-', 1)[1]) + 1
            else:
                raise api.HttpError('YouTube asked to resume without a byte range', 308)
            if offset >= size:
                raise api.HttpError('YouTube reported the upload complete but returned no video')

    def video(self, ident):
        response = api.request('GET', DATA + '/videos?part=snippet,status,statistics&id=' + ident,
                               headers=self.headers())
        items = response.json().get('items') or []
        if not items:
            raise api.HttpError('YouTube has no video with id ' + ident)
        return items[0]

    def statistics(self, ident):
        item = self.video(ident)
        stats = item.get('statistics') or {}
        # Hidden like counts are absent, not zero.
        return {key: int(value) for key, value in
                (('views', stats.get('viewCount')), ('likes', stats.get('likeCount')),
                 ('comments', stats.get('commentCount'))) if value is not None}

    def analytics(self, ident, start, end):
        """Read video-level Analytics metrics; unavailable scopes raise."""
        query = '?ids=channel==MINE&startDate={}&endDate={}&metrics={}&filters=video=={}'.format(
            day(start), day(end), ','.join(ANALYTICS_METRICS), ident)
        response = api.request('GET', ANALYTICS + query, headers=self.headers())
        value = response.json()
        headers = [row.get('name') for row in value.get('columnHeaders') or []]
        rows = value.get('rows') or []
        if not rows:
            return {}
        return {name: number for name, number in zip(headers, rows[0])
                if name not in ('day',) and isinstance(number, (int, float)) and not isinstance(number, bool)}


    def retention(self, ident, start, end):
        """Audience retention curve: share still watching at each point of the video (0..1 of runtime)."""
        query = ('?ids=channel==MINE&startDate={}&endDate={}&metrics=audienceWatchRatio'
                 '&dimensions=elapsedVideoTimeRatio&filters=video=={}&sort=elapsedVideoTimeRatio').format(
            day(start), day(end), ident)
        response = api.request('GET', ANALYTICS + query, headers=self.headers())
        rows = response.json().get('rows') or []
        return [float(r[1]) for r in rows if len(r) > 1]
