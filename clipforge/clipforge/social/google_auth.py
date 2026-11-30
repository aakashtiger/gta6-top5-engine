"""One-time OAuth consent in the user's own browser.

The user downloads a Desktop-app client JSON from Google Cloud and runs this
once. It opens Google's consent page on a loopback port, captures the code,
exchanges it for a refresh token, proves which channel was authorised, and
stores the result in secrets/social.json. No token is printed.
"""
import base64
import hashlib
import json
import os
import secrets
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse
import time
import webbrowser

from . import api
from .youtube import TOKEN_URL, YouTube

AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
SCOPES = (
    'https://www.googleapis.com/auth/youtube.upload',
    'https://www.googleapis.com/auth/youtube.readonly',
    'https://www.googleapis.com/auth/yt-analytics.readonly',
)


def client_from_file(path):
    """Read the Desktop-app OAuth client JSON without touching its contents."""
    source = Path(path)
    try:
        value = json.loads(source.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        raise ValueError('OAuth client file not found: ' + str(source)) from None
    except json.JSONDecodeError as error:
        raise ValueError('OAuth client file is not valid JSON: ' + str(error)) from None
    block = value.get('installed') if isinstance(value, dict) else None
    if not block:
        raise ValueError('Use the Desktop app client JSON (it has an "installed" block), '
                         'not a web client')
    missing = [key for key in ('client_id', 'client_secret') if not block.get(key)]
    if missing:
        raise ValueError('OAuth client file is missing ' + ', '.join(missing))
    return {'client_id': block['client_id'], 'client_secret': block['client_secret'],
            'project_id': block.get('project_id') or ''}


def pkce():
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(64)).decode('ascii').rstrip('=')
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).decode('ascii').rstrip('=')
    return verifier, challenge


def auth_url(app, redirect, state, challenge, scopes=SCOPES):
    return AUTH_URL + '?' + urlencode({
        'client_id': app['client_id'],
        'redirect_uri': redirect,
        'response_type': 'code',
        'scope': ' '.join(scopes),
        'access_type': 'offline',
        'prompt': 'consent',
        'include_granted_scopes': 'false',
        'state': state,
        'code_challenge': challenge,
        'code_challenge_method': 'S256',
    })


class _Catcher(BaseHTTPRequestHandler):
    def do_GET(self):
        query = parse_qs(urlparse(self.path).query)
        if query.get('code') or query.get('error'):
            self.server.result = query
        page = ('<html><body style="font-family:sans-serif;margin:3rem">'
                '<h2>Authorisation received</h2><p>Return to the terminal. '
                'You can close this tab.</p></body></html>')
        body = page.encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def wait_for_code(server, timeout):
    deadline = time.time() + timeout
    server.timeout = 1
    while time.time() < deadline:
        server.handle_request()
        result = getattr(server, 'result', None)
        if result:
            return result
    raise ValueError(f'Google consent was not completed within {timeout} seconds')


def exchange(app, code, verifier, redirect):
    response = api.request('POST', TOKEN_URL, headers={
        'Content-Type': 'application/x-www-form-urlencoded',
    }, body=urlencode({
        'client_id': app['client_id'],
        'client_secret': app['client_secret'],
        'code': code,
        'code_verifier': verifier,
        'grant_type': 'authorization_code',
        'redirect_uri': redirect,
    }).encode())
    value = response.json()
    if not value.get('refresh_token'):
        raise ValueError('Google returned no refresh token. Remove this app from your Google '
                         'account permissions, then run the login again.')
    return value


