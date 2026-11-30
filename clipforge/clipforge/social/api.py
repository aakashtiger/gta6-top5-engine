"""Minimal JSON transport with bounded retries and explicit failures."""
import json
import re
import time

import requests

RETRY_STATUS = {429, 500, 502, 503, 504}
SENSITIVE = re.compile(r'(access_token|client_secret|refresh_token|fb_exchange_token|code_verifier|code)=([^&\s]+)')


def redact(text):
    """Keep bearer tokens out of terminal output and error messages."""
    return SENSITIVE.sub(r'\1=REDACTED', str(text))


class HttpError(ValueError):
    """A platform call failed in a way the caller must see, never paper over."""

    def __init__(self, message, status=None, body='', headers=None):
        super().__init__(message)
        self.status = status
        self.body = body
        self.headers = headers or {}


class Response:
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = {str(k).lower(): v for k, v in (headers or {}).items()}
        self.body = body or b''

    @property
    def ok(self):
        return 200 <= self.status < 300

    def json(self):
        try:
            return json.loads(self.body.decode('utf-8')) if self.body else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            text = self.body[:500].decode('utf-8', 'replace')
            raise HttpError('Platform returned a non-JSON response', self.status, text, self.headers) from None


def _delay(response, attempt):
    retry_after = response.headers.get('retry-after') if response is not None else None
    try:
        if retry_after is not None:
            return min(max(float(retry_after), 1.0), 30.0)
    except (TypeError, ValueError):
        pass
    return min(2.0 ** attempt, 30.0)


def request(method, url, headers=None, json_body=None, body=None, expected=(200,),
            timeout=60, retries=2):
    """Perform one platform call and return a Response, or raise HttpError."""
    hdrs = dict(headers or {})
    data = body
    if json_body is not None:
        data = json.dumps(json_body, ensure_ascii=False).encode('utf-8')
        hdrs.setdefault('Content-Type', 'application/json; charset=UTF-8')
    last = None
    for attempt in range(retries + 1):
        try:
            raw = requests.request(method, url, headers=hdrs, data=data, timeout=timeout)
        except requests.RequestException as error:
            last = HttpError(f'Network error contacting the platform: {error}')
            if attempt < retries:
                time.sleep(_delay(None, attempt))
                continue
            raise last from None
        response = Response(raw.status_code, raw.headers, raw.content)
        if response.status in expected:
            return response
        text = response.body[:800].decode('utf-8', 'replace')
        last = HttpError(redact(f'{method} {url} returned {response.status}: {text}'), response.status, text, response.headers)
        if response.status in RETRY_STATUS and attempt < retries:
            time.sleep(_delay(response, attempt))
            continue
        raise last
    raise last or HttpError('Platform call failed without a response')
