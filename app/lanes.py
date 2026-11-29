"""One visible lane at a time; every other lane is explicitly parked.

The failure this prevents: a listicle was opened with five clips selected, left
at ``needs_sources``, and a later explainer folder silently became "the" active
episode because the brief only looked at the newest folder. Nothing in the media
gates was broken. The work simply disappeared from the controller's view, so
nobody finished it.

Rules:

* A lane is an episode folder (``outputs/top5/<id>``) or a separate-clip batch
  (``outputs/clips/<id>``) that has a ``state.json``.
* ``published``, ``finished``, ``scheduled``, ``retired`` and ``cancelled`` are
  terminal. A scheduled upload needs no further agent action, so it must not
  keep a lane open forever.
* At most one non-terminal lane may be unparked. ``activate()`` refuses to make
  a lane current while another lane is open, and ``park()`` requires a written
  reason. Every parked lane stays in ``brief`` until it is resumed or retired.
* ``audit()`` reports the lanes and flags more than one open lane, or a lane
  parked longer than the configured limit. The ``lanes`` command exits non-zero
  on those violations.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

TERMINAL = {'published', 'finished', 'scheduled', 'retired', 'cancelled'}
DEFAULT_MAX_PARKED_HOURS = 24
MIN_REASON_WORDS = 3


def _now(at=None):
    return at or datetime.now(timezone.utc)


def _parse(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None


def _read(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n',
                          encoding='utf-8')


def _root(path):
    path = Path(path).resolve()
    for parent in path.parents:
        if (parent / 'outputs' / 'top5').is_dir() and (parent / 'outputs' / 'clips').is_dir():
            return parent
    raise ValueError('Lane is outside a workspace with outputs/top5 and outputs/clips: ' + str(path))


def describe(path):
    """One lane's visible state, without guessing at missing fields."""
    path = Path(path).resolve()
    state = _read(path / 'state.json')
    status = str(state.get('status') or 'unknown')
    parked = state.get('parked') if isinstance(state.get('parked'), dict) else None
    return {
        'id': path.name,
        'kind': 'episode' if path.parent.name == 'top5' else 'batch',
        'path': str(path),
        'status': status,
        'terminal': status in TERMINAL,
        'parked': parked,
        'updated_at': state.get('updated_at'),
        'detail': str(state.get('detail') or state.get('next_action') or ''),
    }


def all_lanes(root):
    root = Path(root)
    rows = []
    for base in (root / 'outputs' / 'top5', root / 'outputs' / 'clips'):
        if not base.is_dir():
            continue
        for path in sorted(base.iterdir()):
            if (path / 'state.json').is_file():
                rows.append(describe(path))
    return rows


def find(root, ident):
    """Resolve a lane by folder ID, whether it is an episode or a clip batch."""
    for row in all_lanes(root):
        if row['id'] == ident:
            return Path(row['path'])
    raise ValueError('No lane with that ID: ' + str(ident))


def open_lanes(root):
    return [row for row in all_lanes(root) if not row['terminal'] and not row['parked']]


def parked_lanes(root):
    return [row for row in all_lanes(root) if not row['terminal'] and row['parked']]


def _other_open(path, root=None):
    root = root or _root(path)
    here = str(Path(path).resolve())
    return [row for row in open_lanes(root) if row['path'] != here]


def _block_message(others):
    lines = ['Another lane is already open:']
    for row in others:
        lines.append(f"  {row['id']} [{row['kind']}] {row['status']} — {row['detail'][:120]}")
    lines.append('Finish it, or park it explicitly: top5.py park <lane> --reason "..."')
    return '\n'.join(lines)


def park(path, reason):
    """Keep an unfinished lane visible but out of the current slot."""
    words = str(reason or '').split()
    if len(words) < MIN_REASON_WORDS:
        raise ValueError('Record why this lane is parked in at least three words')
    lane = describe(path)
    if lane['terminal']:
        raise ValueError('A terminal lane does not need parking: ' + lane['id'])
    state = _read(Path(path) / 'state.json')
    state['parked'] = {'reason': ' '.join(words), 'at': _now().isoformat()}
    _write(Path(path) / 'state.json', state)
    return describe(path)


def activate(path):
    """Make this lane current, refusing to hide another open lane."""
    lane = describe(path)
    if lane['terminal']:
        return lane
    others = _other_open(path)
    if others:
        raise ValueError(_block_message(others))
    state = _read(Path(path) / 'state.json')
    if state.pop('parked', None) is not None:
        _write(Path(path) / 'state.json', state)
    return describe(path)


def resume(path):
    return activate(path)


def retire(path, reason):
    """Close a lane that will never be finished, without deleting its evidence."""
    words = str(reason or '').split()
    if len(words) < MIN_REASON_WORDS:
        raise ValueError('Record why this lane is retired in at least three words')
    path = Path(path).resolve()
    lane = describe(path)
    if lane['terminal']:
        raise ValueError('Lane is already terminal: ' + lane['id'])
    root = _root(path)
    dest = root / 'outputs' / 'retired' / path.name
    if dest.exists():
        raise ValueError('A retired copy already exists: ' + str(dest))
    state = _read(path / 'state.json')
    state.update(status='retired', retired_at=_now().isoformat(),
                 retire_reason=' '.join(words), detail='Retired: ' + ' '.join(words))
    _write(path / 'state.json', state)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(path), str(dest))
    return {'id': lane['id'], 'kind': lane['kind'], 'retired_to': str(dest),
            'reason': ' '.join(words)}


def _hours_since(stamp, at):
    when = _parse(stamp)
    if not when:
        return None
    return round((at - when).total_seconds() / 3600, 1)


def audit(root, at=None, max_parked_hours=DEFAULT_MAX_PARKED_HOURS):
    at = _now(at)
    lanes = all_lanes(root)
    open_rows = [row for row in lanes if not row['terminal'] and not row['parked']]
    parked = [row for row in lanes if not row['terminal'] and row['parked']]
    terminal = [row for row in lanes if row['terminal']]
    violations = []
    if len(open_rows) > 1:
        violations.append('More than one lane is open: ' + ', '.join(row['id'] for row in open_rows)
                          + '. Park all but the current lane with top5.py park --reason.')
    for row in parked:
        hours = _hours_since(row['parked'].get('at'), at)
        if hours is not None and hours > max_parked_hours:
            violations.append(f"Lane parked {hours:.1f}h, over the {max_parked_hours:g}h limit: {row['id']}")
    lines = []
    for row in open_rows:
        lines.append(f"Open lane: {row['id']} [{row['kind']}] {row['status']} — {row['detail'] or 'no next action recorded'}")
    for row in parked:
        hours = _hours_since(row['parked'].get('at'), at)
        age = f"{hours:.1f}h ago" if hours is not None else 'at an unrecorded time'
        lines.append(f"Parked lane: {row['id']} [{row['kind']}] {row['status']} — parked {age}: {row['parked'].get('reason')}")
    for row in violations:
        lines.append('LANE BLOCK: ' + row)
    return {
        'open': open_rows,
        'parked': parked,
        'terminal_count': len(terminal),
        'violations': violations,
        'lines': lines,
        'max_parked_hours': max_parked_hours,
    }
