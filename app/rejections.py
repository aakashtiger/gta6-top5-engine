"""Persistent memory of clips the user has rejected.

A validation gate only protects the build that runs it. Without memory, the same
weak clip comes back in the next research pass under a new title: the underpass
wedge, the dark pileup, the explosion whose payoff is a death screen. This ledger
is the durable answer.

Every selection checks three identities before it is allowed to continue:

* the canonical source URL;
* the source file's SHA-256;
* the stable ``event_key`` from the manifest.

Any match refuses the clip with the reason the user gave. A rejection has no
expiry: redownloading, re-cutting or renaming the upload does not clear it. Only
an explicit new editorial decision could, and this module does not pretend to
make one.

The ledger lives in ``data/rejected-events.json``. Tests pass their own
``ledger_path`` so a temporary rejection never touches production history.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from workspace import ROOT

VERSION = 1
LEDGER = ROOT / 'data' / 'rejected-events.json'


def _path(ledger_path=None):
    return Path(ledger_path) if ledger_path else LEDGER


def _now():
    return datetime.now(timezone.utc).isoformat()


def _canonical(url):
    """Use the production canonicalizer without creating an import cycle."""
    if not url:
        return None
    try:
        from top5_engine import canonical
        return canonical(url)
    except Exception:
        return str(url).strip().lower().rstrip('/')


def load(ledger_path=None):
    path = _path(ledger_path)
    if not path.exists():
        return {'version': VERSION, 'rejections': []}
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as error:
        raise ValueError(f'Cannot read rejection ledger {path.name}: {error}') from None
    if not isinstance(data, dict) or not isinstance(data.get('rejections'), list):
        raise ValueError(f'Rejection ledger {path.name} must contain a rejections list')
    return data


def _identity(entry):
    return {
        'url_key': entry.get('url_key'),
        'sha256': entry.get('sha256'),
        'event_key': entry.get('event_key'),
    }


def find(source=None, moment=None, ledger_path=None):
    """Return the rejection that matches this source/moment, if any."""
    source = source or {}
    moment = moment or {}
    url_key = _canonical(source.get('url'))
    sha = source.get('sha256')
    event_key = moment.get('event_key')
    for row in load(ledger_path)['rejections']:
        if row.get('status', 'rejected') != 'rejected':
            continue
        matched = []
        if url_key and row.get('url_key') == url_key:
            matched.append('source URL')
        if sha and row.get('sha256') == sha:
            matched.append('source file SHA-256')
        if event_key and row.get('event_key') == event_key:
            matched.append('event key')
        if matched:
            return {**row, 'matched': matched}
    return None


def require_clear(source, moment=None, ledger_path=None):
    """Raise when this clip was already rejected by the user.

    This runs before editorial scoring so a rejected clip cannot be made
    eligible by rewriting its score or narration.
    """
    found = find(source, moment, ledger_path)
    if not found:
        return True
    reasons = ', '.join(found['matched'])
    reason = str(found.get('reason') or '').strip().rstrip('.')
    raise ValueError(
        f'This clip is in the user-rejection ledger ({reasons}): '
        f'{reason}. Do not reselect it, re-cut it or rename the '
        f'upload; find a different event: {source.get("id")}')


def add(url=None, sha256=None, event_key=None, reason=None, source_id=None,
        episode=None, rejected_by='user', ledger_path=None):
    """Record a rejected clip and return the stored entry.

    At least one identity is required. The first rejection time is preserved if
    the same clip is reported again; the reason is updated because it is the
    useful part of the memory.
    """
    reason = str(reason or '').strip()
    if not reason:
        raise ValueError('Record why this clip was rejected; a bare rejection cannot guide the next pass')
    url_key = _canonical(url)
    if not any((url_key, sha256, event_key)):
        raise ValueError('A rejection needs a source URL, a file SHA-256 or an event key')
    entry = {
        'url': url,
        'url_key': url_key,
        'sha256': sha256,
        'event_key': event_key,
        'source_id': source_id,
        'episode': episode,
        'reason': reason,
        'rejected_by': rejected_by,
        'rejected_at': _now(),
        'status': 'rejected',
    }
    path = _path(ledger_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = load(path)
    rows = data['rejections']
    previous = next((row for row in rows
                     if (url_key and row.get('url_key') == url_key)
                     or (sha256 and row.get('sha256') == sha256)
                     or (event_key and row.get('event_key') == event_key)), None)
    if previous:
        entry['rejected_at'] = previous.get('rejected_at', entry['rejected_at'])
        previous.update(entry)
        saved = previous
    else:
        rows.append(entry)
        saved = entry
    data['version'] = VERSION
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n',
                         encoding='utf-8')
    os.replace(temporary, path)
    return saved
