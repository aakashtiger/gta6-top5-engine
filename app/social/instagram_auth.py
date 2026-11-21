"""Exchange a short-lived Meta token for a 60-day token and find the IG account.

The setup token is read from a small JSON file the user creates, never from a
chat message. The long-lived token and app secret are stored in
secrets/social.json; the setup file can then be deleted.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

from . import api, credentials
from .instagram import DEFAULT_VERSION, GRAPH, Instagram


def exchange(app_id, app_secret, short_token, version=DEFAULT_VERSION):
    query = urlencode({'grant_type': 'fb_exchange_token', 'client_id': app_id,
                       'client_secret': app_secret, 'fb_exchange_token': short_token})
    value = api.request('GET', f'{GRAPH}/{version}/oauth/access_token?' + query).json()
    if not value.get('access_token'):
        raise api.HttpError('Meta did not return a long-lived token; check the app id, secret and permissions')
    return value


def accounts(token, version=DEFAULT_VERSION):
    query = urlencode({'fields': 'id,name,access_token,instagram_business_account{id,username}',
                       'access_token': token})
    value = api.request('GET', f'{GRAPH}/{version}/me/accounts?' + query).json()
    return value.get('data') or []


def login(setup_file, expected, version=DEFAULT_VERSION):
    source = Path(setup_file)
    try:
        setup = json.loads(source.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        raise ValueError('Setup file not found: ' + str(source)) from None
    missing = [key for key in ('app_id', 'app_secret', 'short_token') if not setup.get(key)]
    if missing:
        raise ValueError('Setup file is missing ' + ', '.join(missing))
    tokens = exchange(setup['app_id'], setup['app_secret'], setup['short_token'], version)
    token = tokens['access_token']
    pages = accounts(token, version)
    expected = expected.lstrip('@').lower()
    matches = [page['instagram_business_account'] for page in pages
               if (page.get('instagram_business_account') or {}).get('username', '').lower() == expected]
    if len(matches) != 1:
        found = [page.get('instagram_business_account', {}).get('username') for page in pages
                 if page.get('instagram_business_account')]
        raise ValueError(f'Found {len(matches)} Instagram accounts named @{expected} across '
                         f'{len(pages)} Facebook Page(s). Linked accounts: {found}. '
                         'Link the Instagram account to a Facebook Page first.')
    page = next(page for page in pages
                if (page.get('instagram_business_account') or {}).get('username', '').lower() == expected)
    account = page['instagram_business_account']
    seconds = int(tokens.get('expires_in') or 0)
    expires = (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(timespec='seconds') if seconds else None
    return {**account, 'access_token': page.get('access_token') or token,
            'user_access_token': token, 'page_id': page.get('id'),
            'expires_at': expires,
            'app_id': setup['app_id'], 'app_secret': setup['app_secret'],
            'graph_version': version}


def save(value, path=None):
    file = Path(path or credentials.path())
    data = json.loads(file.read_text(encoding='utf-8-sig')) if file.exists() else {}
    if not isinstance(data, dict):
        raise ValueError('Existing social credentials must be a JSON object')
    block = data.setdefault('instagram', {})
    block.update({'access_token': value['access_token'], 'ig_user_id': value['id'],
                  'username': value.get('username'), 'graph_version': value['graph_version'],
                  'app_id': value['app_id'], 'app_secret': value['app_secret']})
    if value.get('user_access_token'):
        block['user_access_token'] = value['user_access_token']
    if value.get('page_id'):
        block['page_id'] = value['page_id']
    if value.get('expires_at'):
        block['token_expires_at'] = value['expires_at']
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(data, indent=2), encoding='utf-8')
    try:
        file.chmod(0o600)
    except OSError:
        pass
    return file


def refresh(path=None):
    """Extend the stored long-lived user token, then re-fetch its Page token.

    A Page access token is derived from the user token and can be invalidated
    when the user token changes, so refreshing the user token alone is not
    enough: the linked Page is looked up again and its token replaces the old
    one. Re-login is required only once the stored token has actually expired.
    """
    file = Path(path or credentials.path())
    data = json.loads(file.read_text(encoding='utf-8-sig'))
    block = data.get('instagram') or {}
    missing = [key for key in ('app_id', 'app_secret') if not block.get(key)]
    if missing:
        raise ValueError('Instagram token cannot be refreshed without ' + ', '.join(missing))
    source = block.get('user_access_token') or block.get('access_token')
    if not source:
        raise ValueError('Instagram token cannot be refreshed without user_access_token')
    version = block.get('graph_version') or DEFAULT_VERSION
    tokens = exchange(block['app_id'], block['app_secret'], source, version)
    user_token = tokens['access_token']
    pages = accounts(user_token, version)
    page_id = block.get('page_id')
    page = next((entry for entry in pages if page_id and str(entry.get('id')) == str(page_id)), None)
    if page is None:
        username = (block.get('username') or '').lower()
        page = next((entry for entry in pages
                     if (entry.get('instagram_business_account') or {}).get('username', '').lower() == username),
                    None)
    if page is None:
        raise ValueError('The refreshed user token cannot see the Facebook Page linked to '
                         f'@{block.get("username")}; link the Page again and re-run instagram-login')
    seconds = int(tokens.get('expires_in') or 0)
    block['user_access_token'] = user_token
    block['access_token'] = page.get('access_token') or user_token
    block['page_id'] = page.get('id')
    if seconds:
        block['token_expires_at'] = (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(timespec='seconds')
    data['instagram'] = block
    file.write_text(json.dumps(data, indent=2), encoding='utf-8')
    return {'saved': str(file), 'account': {'id': block.get('ig_user_id'),
                                            'username': block.get('username')},
            'expires_at': block.get('token_expires_at'),
            'days_left': round(seconds / 86400, 1) if seconds else None}


def identity(token, version=DEFAULT_VERSION):
    return Instagram({'access_token': token, 'ig_user_id': 'me',
                      'graph_version': version}).account()
