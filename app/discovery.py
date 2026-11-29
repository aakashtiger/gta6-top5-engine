"""Discovery findings, one row per lead, carrying what its method must record.

The coverage ledger says a method ran. This ledger says what came back, with the
fields the source table demands (a stream id and its UTC start, a video id with
its real publish date and duration, a post id with author and timestamp). A lead
that cannot fill those fields is not a lead: it cannot be dated, credited or
checked later, so it is refused at the door instead of quietly padding a pool.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import source_coverage

FINDINGS = Path(source_coverage.LEDGER).parent / 'discovery-findings.jsonl'


def _now():
    return datetime.now(timezone.utc).isoformat()


def _path(root=None):
    return (Path(root) / 'data' / 'discovery-findings.jsonl') if root else FINDINGS


def finding_id(platform, url):
    return hashlib.sha256(f'{platform}|{url}'.encode()).hexdigest()[:16]


def url_key(url):
    """Normalised URL used to match a finding with the media it became.

    Local on purpose: the controller's `canonical()` would make this module
    depend on `top5_engine`. The only differences seen between a recorded
    finding and the URL later fetched are a trailing slash, a `www.`/`m.` host
    prefix and a share fragment, so those are what this removes.
    """
    from urllib.parse import urlsplit, urlunsplit
    parts = urlsplit(str(url or '').strip())
    host = (parts.hostname or '').lower()
    for prefix in ('www.', 'm.'):
        host = host.removeprefix(prefix)
    return urlunsplit((parts.scheme.lower() or 'https', host,
                       parts.path.rstrip('/'), parts.query, ''))


def index(rows=None, root=None):
    """First time each URL was found, keyed by `url_key`."""
    found = {}
    for row in (read(root=root) if rows is None else rows):
        key = url_key(row.get('url'))
        at = row.get('at')
        if not key or not at:
            continue
        found[key] = at if key not in found else min(found[key], at)
    return found


def discovered_at(url, rows=None, root=None):
    """When this URL was first discovered, or None when the ledger lacks it."""
    return index(rows, root).get(url_key(url))


def missing(platform, method, fields):
    """Field names a finding still has to supply, honouring '|' alternatives."""
    gaps = []
    for spec in source_coverage.must_record(platform, method):
        options = spec.split('|')
        present = False
        for option in options:
            value = (fields or {}).get(option)
            if value is None:
                continue
            if isinstance(value, str) and not value.strip():
                continue
            present = True
            break
        if not present:
            gaps.append(spec)
    return gaps


def record(platform, method, url, fields=None, *, note='', root=None, at=None):
    """Append one lead. Missing required evidence is an error, not an empty cell."""
    key = (str(platform), str(method))
    if key not in source_coverage.KEYS:
        raise ValueError('Unknown source method: ' + '/'.join(key))
    text = str(url or '').strip()
    if not text:
        raise ValueError('A finding needs the real URL it came from')
    gaps = missing(platform, method, fields)
    if gaps:
        raise ValueError('Missing required evidence for ' + '/'.join(key) + ': ' + ', '.join(gaps))
    clean = {name: (value if isinstance(value, (int, float)) else str(value).strip())
             for name, value in (fields or {}).items()}
    row = {'at': at or _now(), 'id': finding_id(key[0], text),
           'platform': key[0], 'method': key[1], 'url': text,
           'note': str(note or '').strip(), **clean}
    path = _path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + '\n')
    return row


def read(root=None):
    path = _path(root)
    rows = []
    if path.is_file():
        for line in path.read_text(encoding='utf-8').splitlines():
            if line.strip():
                rows.append(json.loads(line))
    return rows


def distinct(rows=None, root=None):
    """Latest view per URL, so a re-run does not inflate the count."""
    rows = read(root=root) if rows is None else rows
    found = {}
    for row in rows:
        found[row['id']] = row
    return list(found.values())
