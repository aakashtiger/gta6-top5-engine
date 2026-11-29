"""Append-only failure ledger for the production gates.

Every rejected build, review or publish attempt is a fact about the footage, not
an opinion about the agent. The ledger keeps those facts so the same weak source,
wrong crop or fabricated claim is not tried again in a later pass. It also makes
recurrence visible: the second identical failure is a process bug, not bad luck.

The ledger is append-only JSON Lines under ``data/failure-log.jsonl``. Nothing
here deletes history, changes a gate threshold or turns a failure into a pass.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from workspace import ROOT

LOG_NAME = 'failure-log.jsonl'
MAX_RETRIES = {'clip': 2, 'export': 2, 'review': 2}
_ID = re.compile(r'\b[0-9a-f]{8,}\b', re.I)
_NUMBER = re.compile(r'\d+(?:\.\d+)?')


def log_path(root=None):
    return Path(root or ROOT) / 'data' / LOG_NAME


def normalise(text):
    """Reduce an error to its stable shape so recurrence is measurable.

    Source ids, timestamps and measured seconds differ between attempts even
    when the underlying failure is identical. Those values are replaced, but the
    wording is kept so the log stays readable.
    """
    value = ' '.join(str(text or '').split()).strip().lower()
    value = _ID.sub('<id>', value)
    value = _NUMBER.sub('<n>', value)
    return value[:500]


def fingerprint(gate, code=None, detail=''):
    basis = '|'.join(normalise(part) for part in (gate, code, detail))
    return hashlib.sha256(basis.encode('utf-8')).hexdigest()[:20]


def read(root=None):
    path = log_path(root)
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding='utf-8').splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def occurrences(gate, code=None, detail='', root=None):
    target = fingerprint(gate, code, detail)
    return sum(1 for row in read(root) if row.get('fingerprint') == target)


def log(gate, code, detail, *, subject=None, attempt=1, context=None, root=None):
    """Append one failure and return the stored row, including recurrence.

    ``recurrence`` starts at 1 for a new failure. A value of 2 or more means the
    same normalised failure has happened before and the caller must stop
    repeating the same approach.
    """
    gate = str(gate or 'gate').strip()
    code = str(code or 'failed').strip()
    detail = str(detail or '').strip()
    if not detail:
        raise ValueError('A failure needs the actual observed detail, not a label')
    fp = fingerprint(gate, code, detail)
    recurrence = sum(1 for row in read(root) if row.get('fingerprint') == fp) + 1
    row = {
        'at': datetime.now(timezone.utc).isoformat(),
        'gate': gate,
        'code': code,
        'detail': detail,
        'subject': str(subject) if subject is not None else None,
        'attempt': int(attempt),
        'fingerprint': fp,
        'recurrence': recurrence,
        'context': context or {},
    }
    path = log_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + '\n')
    return row


def recurring(threshold=2, root=None):
    """Fingerprints that have happened at least ``threshold`` times."""
    counts = {}
    first = {}
    for row in read(root):
        fp = row.get('fingerprint')
        if not fp:
            continue
        counts[fp] = counts.get(fp, 0) + 1
        first.setdefault(fp, row)
    rows = []
    for fp, count in counts.items():
        if count >= threshold:
            row = dict(first[fp])
            row['count'] = count
            rows.append(row)
    return sorted(rows, key=lambda row: (-row['count'], row.get('at') or ''))


def summary(root=None):
    rows = read(root)
    unique = len({row.get('fingerprint') for row in rows if row.get('fingerprint')})
    gates = {}
    for row in rows:
        gate = row.get('gate') or 'unknown'
        gates[gate] = gates.get(gate, 0) + 1
    return {
        'path': str(log_path(root)),
        'total': len(rows),
        'unique': unique,
        'recurring': len(recurring(threshold=2, root=root)),
        'by_gate': gates,
        'last_at': rows[-1].get('at') if rows else None,
    }


def attempts(state, kind):
    return int(((state or {}).get('retries') or {}).get(kind, 0))


def record_retry(state, kind):
    """Return the updated state with one retry consumed."""
    state = dict(state or {})
    retries = dict(state.get('retries') or {})
    retries[kind] = attempts(state, kind) + 1
    state['retries'] = retries
    return state


def reset_for_inputs(state, kind, input_sha256):
    """Restart the retry count when the inputs behind an attempt change.

    The budget exists to stop rebuilding the *same* source, crop or script.
    Changing any of them is a different attempt, so the counter restarts while
    the append-only failure log keeps every earlier failure. Identical inputs
    keep accumulating and still stop after ``MAX_RETRIES``.
    """
    state = dict(state or {})
    if not input_sha256:
        return state
    marks = dict(state.get('retry_inputs') or {})
    # Fall back to the last accepted export's inputs for older state files that
    # predate ``retry_inputs``.
    baseline = marks.get(kind) or state.get('input_sha256')
    if baseline not in (None, input_sha256):
        retries = dict(state.get('retries') or {})
        retries[kind] = 0
        state['retries'] = retries
    marks[kind] = input_sha256
    state['retry_inputs'] = marks
    return state


def allow_retry(state, kind, *, subject=None, detail=None, root=None):
    """Check the bounded retry budget for one kind of work.

    The budget is deliberately tiny. Retrying a render twice can fix a transient
    encoder or ingest failure; a third identical attempt is wasted work and must
    be replaced by a different source, crop or script.
    """
    used = attempts(state, kind)
    limit = MAX_RETRIES.get(kind, 2)
    if used >= limit:
        log('retry', f'{kind}-budget-exhausted',
            detail or f'{kind} retry budget of {limit} is spent; change the inputs instead',
            subject=subject, attempt=used, context={'kind': kind, 'limit': limit}, root=root)
        return False
    return True
