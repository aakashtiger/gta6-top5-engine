"""Release cadence: one reviewed video per two-hour slot.

YouTube takes a native `status.publishAt` schedule at upload time, so the video
goes public by itself. Instagram has no native schedule, so its slot is queued
here and published by `top5.py social run-due` when the time comes.

The ledger is the only record of which slot a post belongs to. Nothing is marked
published without the platform's real response, and a slot that is already
`publishing` is never retried automatically: a crash after media_publish must be
inspected, not double-posted.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

from top5_engine import ROOT, now, read, write

LEDGER = ROOT / 'data' / 'publish-schedule.json'
DEFAULT_GAP_MINUTES = 120
MINIMUM_LEAD = timedelta(minutes=10)
OPEN_STATUSES = ('queued', 'publishing', 'scheduled')
ANCHOR_STATUSES = OPEN_STATUSES + ('published',)
CLOSED_STATUSES = ('failed', 'cancelled')


def parse(value):
    """Aware ISO 8601 -> UTC datetime. A naive stamp is refused, not guessed."""
    if isinstance(value, datetime):
        moment = value
    else:
        moment = datetime.fromisoformat(str(value).strip())
    if moment.tzinfo is None:
        raise ValueError('Schedule times need an explicit timezone offset: ' + str(value))
    return moment.astimezone(timezone.utc)


def iso(value):
    return parse(value).isoformat(timespec='seconds')


def gap_minutes():
    """The release gap, owned by settings.json so the pipeline stays explicit."""
    try:
        value = int(read(ROOT / 'top5' / 'settings.json').get('release_gap_minutes') or DEFAULT_GAP_MINUTES)
    except (ValueError, OSError):
        value = DEFAULT_GAP_MINUTES
    return value if 30 <= value <= 24 * 60 else DEFAULT_GAP_MINUTES


def cadence():
    return timedelta(minutes=gap_minutes())


def load():
    default = {'version': 1, 'cadence_minutes': gap_minutes(), 'entries': []}
    if not LEDGER.exists():
        return default
    data = read(LEDGER)
    data.setdefault('version', 1)
    data.setdefault('cadence_minutes', gap_minutes())
    data.setdefault('entries', [])
    return data


def entries():
    return load()['entries']


def save(data):
    write(LEDGER, data)


def release_moment(value):
    """The instant a saved post actually goes live, not when we recorded it.

    A scheduled YouTube upload is private at upload time and public at
    `publishAt`, so the gap has to anchor on that release instant. Anchoring on
    `verified_at` would date the slot at the upload instead, which both pushes
    the following slot later than it should be and makes a freshly uploaded
    slot collide with the gap it just created.
    """
    for key in ('publish_at', 'scheduled_for', 'published_at'):
        if value.get(key):
            return parse(value[key])
    evidence = value.get('evidence')
    if evidence:
        try:
            saved = read(Path(evidence))
        except (ValueError, OSError):
            saved = {}
        if isinstance(saved, dict):
            for key in ('scheduled_for', 'publish_at', 'published_at'):
                if saved.get(key):
                    return parse(saved[key])
    return parse(value['verified_at'])


def last_publications():
    """Every real receipt on disk, so a restart cannot forget the last post."""
    found = []
    patterns = ((ROOT / 'outputs' / 'top5', '*/publication-receipt.json'),
                (ROOT / 'outputs' / 'clips', '*/videos/*/publication-receipt.json'))
    for base, pattern in patterns:
        for path in base.glob(pattern):
            try:
                data = read(path)
            except (ValueError, OSError):
                continue
            for platform in ('youtube', 'instagram'):
                value = data.get(platform) or {}
                if value.get('status') != 'published' or not value.get('verified_at'):
                    continue
                try:
                    found.append(release_moment(value))
                except (ValueError, KeyError, TypeError):
                    continue
    return found


def last_slot(before=None):
    """The latest time already taken by a post or the open queue.

    `before` keeps two platforms of the same video from counting as each
    other's two-hour gap.
    """
    moments = list(last_publications())
    moments.extend(parse(entry['run_at']) for entry in entries()
                   if entry.get('status') in ANCHOR_STATUSES)
    if before is not None:
        moments = [moment for moment in moments if moment < parse(before)]
    return max(moments) if moments else None


def next_slot(at=None):
    """The earliest slot that keeps the two-hour gap and gives uploads time."""
    at = parse(at) if at else datetime.now(timezone.utc)
    latest = last_slot()
    earliest = latest + cadence() if latest else at
    return max(earliest, at + MINIMUM_LEAD).replace(microsecond=0)


def validate(entry, data=None):
    """Refuse a slot that would bunch two videos or repeat a target."""
    data = data or load()
    slot = parse(entry['run_at'])
    latest = last_slot(before=slot)
    if latest and slot < latest + cadence():
        raise ValueError('Slot ' + iso(slot) + ' is inside the two-hour gap after ' + iso(latest))
    target = entry.get('target') or {}
    for existing in data['entries']:
        same_target = (existing.get('target') or {}) == target
        if parse(existing['run_at']) == slot and not same_target:
            raise ValueError('Slot ' + iso(slot) + ' already belongs to another video')
        if (existing.get('status') in OPEN_STATUSES and same_target
                and existing.get('platform') == entry.get('platform')):
            raise ValueError('That target is already scheduled on ' + str(entry.get('platform')))


def add_many(rows):
    """Validate every row before writing one consistent ledger update."""
    data = load()
    for row in rows:
        validate(row, data)
        data['entries'].append(row)
    save(data)
    return rows


def mark(ident, **fields):
    data = load()
    for entry in data['entries']:
        if entry.get('id') == ident:
            entry.update(fields)
            entry['updated_at'] = now()
            save(data)
            return entry
    raise ValueError('Unknown schedule entry: ' + str(ident))


def due(at=None):
    at = parse(at) if at else datetime.now(timezone.utc)
    rows = [entry for entry in entries()
            if entry.get('platform') == 'instagram'
            and entry.get('status') == 'queued'
            and parse(entry['run_at']) <= at]
    return sorted(rows, key=lambda entry: entry['run_at'])


def open_entries():
    return [entry for entry in entries() if entry.get('status') in OPEN_STATUSES]


def pending():
    return [entry for entry in entries() if entry.get('status') == 'queued']


def describe(at=None):
    """Small read-only view used by the CLI and the worker heartbeat."""
    at = parse(at) if at else datetime.now(timezone.utc)
    return {'now': iso(at), 'next_slot': iso(next_slot(at)),
            'pending': pending(), 'open': open_entries(),
            'ledger': str(LEDGER)}


