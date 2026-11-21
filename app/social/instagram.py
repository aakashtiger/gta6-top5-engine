"""Instagram Graph API publishing and insights for the professional account.

Two publishing paths are supported: a hosted HTTPS video URL that Meta pulls,
or a resumable upload of the local reviewed export to rupload.facebook.com.
The CLI prefers the local file so the exact reviewed bytes are what gets posted;
a local path is never passed as video_url.

There is no native scheduling in the Graph API, so our CLI holds the target
time and publishes when due.
"""
import re
import time
from pathlib import Path
from urllib.parse import urlencode

from . import api

GRAPH = 'https://graph.facebook.com'
UPLOAD_HOST = 'https://rupload.facebook.com'
DEFAULT_VERSION = 'v27.0'
INSIGHT_METRICS = ('views', 'reach', 'likes', 'comments', 'shares', 'saved')
LOCAL_HOSTS = re.compile(r'^(localhost|127\.|0\.0\.0\.0|10\.|192\.168\.|169\.254\.|\[::1\]$|.*\.local$)', re.I)


def public_url(value):
    from urllib.parse import urlparse
    parsed = urlparse(str(value or ''))
    if parsed.scheme != 'https' or not parsed.hostname:
        raise ValueError('Instagram needs a public HTTPS video URL, not a local path')
    if LOCAL_HOSTS.match(parsed.hostname):
        raise ValueError('Instagram cannot fetch a private or local URL; host the export publicly first')
    return str(value)


class Instagram:
    def __init__(self, credentials):
        missing = [key for key in ('access_token', 'ig_user_id') if not credentials.get(key)]
        if missing:
            raise ValueError('Instagram credentials missing: ' + ', '.join(missing))
        self.credentials = credentials
        self.version = credentials.get('graph_version') or DEFAULT_VERSION
        self.user = str(credentials['ig_user_id'])

    def _url(self, path):
        return f'{GRAPH}/{self.version}/{path}'

    def _get(self, path, **params):
        params['access_token'] = self.credentials['access_token']
        return api.request('GET', self._url(path) + '?' + urlencode(params)).json()

    def _post(self, path, **params):
        params['access_token'] = self.credentials['access_token']
        return api.request('POST', self._url(path), json_body=params).json()

    def account(self):
        value = self._get(self.user, fields='id,username,account_type')
        return {'id': value.get('id'), 'username': value.get('username'),
                'account_type': value.get('account_type')}

    def create_reel(self, video_url, caption, share_to_feed=True):
        caption = caption or ''
        if len(caption) > 2200:
            raise ValueError('Instagram captions are limited to 2200 characters')
        value = self._post(self.user + '/media', media_type='REELS',
                           video_url=public_url(video_url), caption=caption,
                           share_to_feed='true' if share_to_feed else 'false')
        ident = value.get('id')
        if not ident:
            raise api.HttpError('Instagram did not return a container id')
        return ident

    def create_reel_upload(self, caption, share_to_feed=True):
        """Open a resumable session so the local reviewed file can be uploaded."""
        caption = caption or ''
        if len(caption) > 2200:
            raise ValueError('Instagram captions are limited to 2200 characters')
        value = self._post(self.user + '/media', media_type='REELS', upload_type='resumable',
                           caption=caption, share_to_feed='true' if share_to_feed else 'false')
        ident = value.get('id')
        if not ident:
            raise api.HttpError('Instagram did not return a resumable container id')
        return ident

    def upload_video(self, container, path, timeout=900):
        file = Path(path)
        if not file.is_file() or not file.stat().st_size:
            raise ValueError('Upload file is missing or empty: ' + str(file))
        size = file.stat().st_size
        response = api.request('POST', f'{UPLOAD_HOST}/ig-api-upload/{self.version}/{container}',
                               headers={'Authorization': 'OAuth ' + self.credentials['access_token'],
                                        'offset': '0', 'file_size': str(size)},
                               body=file.read_bytes(), expected=(200,), timeout=timeout)
        value = response.json()
        if value.get('success') is not True:
            raise api.HttpError('Instagram resumable upload did not report success',
                                response.status, str(value)[:800])
        return value

    def status(self, container):
        return self._get(container, fields='status_code,status')

    def wait(self, container, timeout=900, interval=10):
        deadline = time.time() + timeout
        while True:
            value = self.status(container)
            state = value.get('status_code')
            if state == 'FINISHED':
                return value
            if state in ('ERROR', 'EXPIRED'):
                raise api.HttpError(f'Instagram container {container} failed: {value.get("status") or state}')
            if time.time() >= deadline:
                raise api.HttpError(f'Instagram did not finish processing container {container} in {timeout} seconds')
            time.sleep(interval)

    def publish(self, container):
        value = self._post(self.user + '/media_publish', creation_id=container)
        ident = value.get('id')
        if not ident:
            raise api.HttpError('Instagram did not return a published media id')
        return ident

    def permalink(self, media):
        value = self._get(media, fields='permalink,media_type,timestamp')
        if not value.get('permalink'):
            raise api.HttpError('Instagram returned no permalink for media ' + media)
        return value

    def media(self, limit=50, pages=5):
        """Recent media with numeric ids; insights need the id, not the shortcode."""
        result, after = [], None
        for _ in range(pages):
            params = {'fields': 'id,permalink,shortcode,caption,timestamp,media_type,media_product_type',
                      'limit': limit}
            if after:
                params['after'] = after
            value = self._get(self.user + '/media', **params)
            result.extend(value.get('data') or [])
            paging = value.get('paging') or {}
            after = (paging.get('cursors') or {}).get('after')
            if not paging.get('next') or not after:
                break
        return result

    def find_media(self, url):
        """Resolve a Reel permalink to the numeric media id insights require."""
        from top5_engine import canonical
        ident = canonical(url).split(':', 1)[1]
        for item in self.media():
            if item.get('shortcode') == ident:
                return item
            if (item.get('permalink') or '').rstrip('/').endswith('/' + ident):
                return item
        raise ValueError('No Instagram media on this account matches ' + url)

    def insights(self, media):
        params = {'metric': ','.join(INSIGHT_METRICS)}
        try:
            value = self._get(media + '/insights', **params)
        except api.HttpError as error:
            if error.status != 400 or 'metric_type' not in str(error):
                raise
            value = self._get(media + '/insights', metric_type='total_value', **params)
        result = {}
        for row in value.get('data') or []:
            name = row.get('name')
            total = row.get('total_value')
            if isinstance(total, dict):
                value_ = total.get('value')
            else:
                values = row.get('values') or []
                value_ = values[-1].get('value') if values else None
            if isinstance(value_, dict):
                value_ = value_.get('value')
            if isinstance(value_, (int, float)) and not isinstance(value_, bool):
                result[name] = value_
        return result
