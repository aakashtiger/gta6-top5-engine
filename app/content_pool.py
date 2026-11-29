"""Shared candidate pool and multi-format batch planning.

One research pass should feed more than one video. The pool keeps a durable,
category-aware record of every inspected lead so the same download, contact
sheet and transcript can be reused by the Top 5, the five-things listicle and a
standalone cut. It sits *upstream* of the existing validate/build/review gates:
a plan is an allocation of distinct events, never a replacement for media QA.

Design rules:

* One candidate card per canonical source URL; the source receipt is stored once.
* Cards carry the observed event, payoff, framing, editorial score and the
  source facts the later build already requires.
* A lane only claims cards that are qualified for that lane. If supply is short
  it reports the shortfall and recommends a smaller valid scope; it never pads.
* A plan never reuses an event, URL or file that already appears in history.
* Parallel work is limited to independent media inspection; the plan and every
  manifest write happen on one thread.

Nothing here downloads automatically in the background, renders or publishes.
"""
from __future__ import annotations

import argparse
import concurrent.futures
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import threading
from urllib.parse import urlparse

import formats as format_registry
import source_coverage as coverage_ledger
from workspace import ROOT
from top5_engine import (
    ALLOWED_PROVENANCE,
    PLATFORMS,
    age_hours,
    canonical,
    digest,
    history,
    invoke,
    is_compilation,
    lock,
    now,
    probe,
    read,
    write,
)

POOLS = ROOT / 'outputs' / 'pool'
DEFAULT_WINDOWS = {'gaming': [3.0, 24.0]}
FALLBACK_WINDOW = [0.0, 720.0]
DEFAULT_WORKERS = 3
MAX_WORKERS = 4
MAX_INSPECTION_SECONDS = 180
# A stream/VOD is not downloaded whole. Anything longer than half an hour must be
# fetched as a window (`--section START-END`); a 12-hour VOD at 1080p is ~2 GB and
# would starve the pool for no editorial benefit. The rule itself lives in
# media_tools.guard_window so every production fetch path shares it.
MAX_WHOLE_DOWNLOAD_SECONDS = 1800
MAX_SECTION_SECONDS = 300

# Freshness is judged when a lead was found, not when the build happens. A source
# that was 3–24 h old at discovery stays valid evidence while it is being
# reviewed; the grace only stops an ancient finding from counting as "fresh"
# forever.
REVIEW_GRACE_HOURS = 48
CARD_STATUSES = ('fetched', 'inspected', 'qualified', 'rejected')
ALLOWED_CONTENT_TYPES = ('gameplay', 'official', 'fan_made', 'generated')

_ASR_LOCK = threading.Lock()


def _clean_id(ident):
    value = str(ident or '').strip().lower()
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,70}', value):
        raise ValueError('Invalid pool ID; use lowercase letters, digits, - and _')
    return value


def folder(ident):
    clean = _clean_id(ident)
    p = POOLS / clean
    if not (p / 'pool.json').is_file():
        raise ValueError('Pool does not exist: ' + clean)
    return p


def _save(p, pool):
    pool['updated_at'] = now()
    write(p / 'pool.json', pool)


def _mutate(p, change):
    """Serialise one read-modify-write of the pool on this process/disk."""
    with lock('pool-' + p.name):
        pool = read(p / 'pool.json')
        result = change(pool)
        _save(p, pool)
        return result


def _set_state(pool, status, detail, **extra):
    pool['state'] = {'status': status, 'detail': detail, 'updated_at': now(), **extra}


def adapter(category):
    """What a category's collector can actually do today."""
    row = format_registry.category_for(category)
    owned = format_registry.formats(category=row['id'])
    return {
        'category': row['id'],
        'label': row['label'],
        'adapter': row.get('adapter'),
        'research': row.get('research'),
        'active': bool(row.get('available')),
        'formats': [{'id': fmt['id'], 'label': fmt['label'],
                     'status': fmt['status'], 'engine': fmt['engine']} for fmt in owned],
        'blocked_reason': next((fmt.get('blocked_reason') for fmt in owned
                                if fmt['status'] != 'active' and fmt.get('blocked_reason')), None),
    }


def new_pool(ident, request, category='gaming', window=None, game=None):
    """Create (or return) a category-aware candidate pool."""
    clean = _clean_id(ident)
    text = str(request or '').strip()
    if not text:
        raise ValueError('Save the actual user request for this pool')
    p = POOLS / clean
    if (p / 'pool.json').is_file():
        return str(p)
    info = adapter(category)
    import games
    resolved_game = games.canonical(game or games.default()) if info['category'] == 'gaming' else None
    if window:
        if len(window) != 2 or float(window[0]) > float(window[1]):
            raise ValueError('window must be [low, high] hours')
        hours = [float(window[0]), float(window[1])]
    else:
        hours = list(DEFAULT_WINDOWS.get(info['category'], FALLBACK_WINDOW))
    enforce_window = info['category'] == 'gaming'
    p.mkdir(parents=True, exist_ok=True)
    pool = {
        'version': 1,
        'id': clean,
        'category': info['category'],
        'category_label': info['label'],
        'adapter': info['adapter'],
        'game': resolved_game,
        'research': info['research'],
        'request': text,
        'window_hours': hours,
        'enforce_window': enforce_window,
        'review_grace_hours': float(
            read(ROOT / 'top5' / 'settings.json').get('review_grace_hours',
                                                     REVIEW_GRACE_HOURS)),
        'source_policy': read(ROOT / 'top5' / 'settings.json').get('source_policy', {})
        if info['category'] == 'gaming' else {},
        'candidates': [],
        'plans': [],
        'created_at': now(),
        'updated_at': now(),
    }
    _set_state(pool, 'collecting',
               'Add candidate URLs and inspect them; planning stays blocked until '
               + ('qualified events supply a lane.' if info['active']
                  else 'this category has an active format adapter: ' + str(info['blocked_reason'])))
    _save(p, pool)
    return str(p)


def _card(item, url, platform, category):
    source_facts = _source_facts(item)
    return {
        'id': item['id'],
        'url': url,
        'platform': platform,
        'category': category,
        'creator': item.get('creator'),
        'title': ((item.get('metadata') or {}).get('title') or '')[:300],
        'published_at': item.get('published_at'),
        'discovered_at': item.get('discovered_at'),
        'duration': item.get('duration'),
        'width': item.get('width'),
        'height': item.get('height'),
        'section': item.get('section'),
        'sha256': item.get('sha256'),
        'file': item.get('file'),
        'status': 'fetched',
        'tags': [],
        'event': {},
        'event_key': None,
        'story': {},
        'face_camera': item.get('face_camera'),
        'face_crop': item.get('face_crop'),
        'payoff_window': None,
        'cuts': None,
        'editorial_score': None,
        'traction': item.get('metrics') or {},
        'inspection': None,
        'rejection': '',
        'notes': '',
        'added_at': now(),
        'updated_at': now(),
        **source_facts,
    }


def _source_facts(item):
    ready, missing = source_ready(item)
    return {
        'game': item['game'] if 'game' in item else 'GTA6',
        'provenance': item.get('provenance') or {},
        'game_verification': item.get('game_verification') or {},
        'content_type': item.get('content_type') or 'unverified',
        'streamer': item.get('streamer'),
        'reuse_basis': item.get('reuse_basis') or {},
        'source_ready': ready,
        'source_missing': missing,
    }


def source_ready(item):
    """Whether a source already carries the facts every build gate requires."""
    import games
    game = item['game'] if 'game' in item else games.default()
    missing = []
    provenance = item.get('provenance') or {}
    if provenance.get('type') not in ALLOWED_PROVENANCE:
        missing.append('primary-capture provenance')
    if not provenance.get('evidence'):
        missing.append('provenance evidence')
    if game:
        expected = games.canonical(game)
        verification = item.get('game_verification') or {}
        if (verification.get('status') != 'verified'
                or not games.accepts(expected, verification.get('game'))
                or not verification.get('evidence')):
            missing.append(f'frame-level {expected} verification')
    if item.get('content_type') not in ALLOWED_CONTENT_TYPES:
        missing.append('content type (gameplay/official/fan_made/generated)')
    if not isinstance(item.get('streamer'), bool):
        missing.append('whether the source is a streamer capture')
    reuse = item.get('reuse_basis') or {}
    if reuse.get('type') in (None, '', 'unknown') or not reuse.get('reference'):
        missing.append('editorial reuse basis')
    return (not missing), missing


def _platform(pool, platform):
    value = str(platform or '').strip().lower()
    if not re.fullmatch(r'[a-z0-9_-]{2,20}', value):
        raise ValueError('Unknown platform')
    if pool['category'] == 'gaming' and value not in PLATFORMS:
        raise ValueError('Unknown gaming source platform: ' + value)
    return value


def _guess_platform(url):
    host = (urlparse(url).hostname or '').lower().removeprefix('www.')
    for name, domains in {
            'youtube': ('youtube.com', 'youtu.be'),
            'twitch': ('twitch.tv',),
            'instagram': ('instagram.com',),
            'x': ('x.com', 'twitter.com'),
            'reddit': ('reddit.com',),
            'tiktok': ('tiktok.com',)}.items():
        if any(host == domain or host.endswith('.' + domain) for domain in domains):
            return name
    return None


def _discovered_at(url):
    """When the findings ledger first saw this URL, or None if it never did."""
    import discovery
    try:
        return discovery.discovered_at(url)
    except Exception:
        return None


def _acquire(p, url, platform, category, creator=None, local=None, start=None, end=None):
    """Download one primary capture once and return its source receipt.

    This is deliberately pool-local: it writes only inside the candidate's own
    source folder, so several workers can run this concurrently. The caller
    merges the result into pool.json on one thread.

    For a multi-hour stream, pass start/end to fetch only that window. The window
    becomes part of the candidate key, because two windows of one stream are two
    different events and must never collide.
    """
    from media_tools import bounded

    canonical(url)  # validates HTTPS before any network work
    window = None
    if start is not None and end is not None:
        if not 0 <= float(start) < float(end):
            raise ValueError('Section must be a real start<end window')
        window = {'start': float(start), 'end': float(end)}
    suffix = f'#{window["start"]:g}-{window["end"]:g}' if window else ''
    key = hashlib.sha256((canonical(url) + suffix).encode()).hexdigest()[:16]
    dest = p / 'sources' / key
    dest.mkdir(parents=True, exist_ok=True)
    receipt = dest / 'source.json'
    item = read(receipt) if receipt.exists() else None
    if item and (not Path(item['file']).is_file()
                 or digest(item['file']) != item.get('sha256')):
        item = None
    if item is not None:
        return item

    info = {}
    error = None
    try:
        info = bounded('metadata', url)
    except RuntimeError as exc:
        if not local:
            raise
        error = str(exc)
    title = (info or {}).get('title') or ''
    if is_compilation(title):
        raise ValueError('Third-party compilation/repost is not primary stream footage: ' + url)
    length = float((info or {}).get('duration') or 0)
    if not local:
        from media_tools import guard_window
        guard_window(length, start, end)
    if local:
        source = Path(local).resolve()
        target = dest / ('source' + source.suffix.lower())
        if not source.is_file():
            raise ValueError('Local source does not exist: ' + str(source))
        if source != target:
            import shutil
            shutil.copy2(source, target)
        media = {'file': str(target), **probe(target)}
    else:
        media = bounded('download', url, dest, start, end)
    if not media.get('has_audio'):
        raise ValueError('Source has no original audio; choose another source.')
    if min(media.get('width') or 0, media.get('height') or 0) < 360:
        raise ValueError('Source resolution too low')
    stamp = (info or {}).get('timestamp') or (info or {}).get('release_timestamp')
    item = {
        'id': key,
        'url': url,
        'platform': platform,
        'creator': creator or (info or {}).get('uploader') or 'UNKNOWN — resolve original creator',
        **media,
        'sha256': digest(media['file']),
        'published_at': datetime.fromtimestamp(stamp, timezone.utc).isoformat() if stamp else None,
        'discovered_at': _discovered_at(url) or now(),
        'metadata': info,
        'section': window,
        'metrics': {'views': (info or {}).get('view_count'),
                    'likes': (info or {}).get('like_count'),
                    'comments': (info or {}).get('comment_count'),
                    'observed_at': now(), 'source': 'yt-dlp' if info else 'unknown'},
        'provenance': {'type': 'unknown', 'evidence': ''},
        'game': None,
        'game_verification': {'status': 'unverified', 'game': '', 'evidence': ''},
        'reuse_basis': {'type': 'unknown', 'reference': ''},
        'content_type': 'unverified',
    }
    if error:
        item['metadata_error'] = error
    write(receipt, item)
    return item


def add_candidate(p, url, platform, creator=None, local=None):
    """Add one source to the pool. Re-adding the same canonical URL is a no-op."""
    pool = read(p / 'pool.json')
    platform = _platform(pool, platform)
    item = _acquire(p, url, platform, pool['category'], creator=creator, local=local)
    item['game'] = pool.get('game')

    def change(current):
        existing = next((c for c in current['candidates'] if c['id'] == item['id']), None)
        if existing:
            existing.update({'file': item['file'], 'sha256': item['sha256'],
                             'duration': item.get('duration'),
                             'width': item.get('width'), 'height': item.get('height'),
                             'updated_at': now()})
            return existing
        card = _card(item, url, platform, current['category'])
        current['candidates'].append(card)
        _set_state(current, 'collecting',
                   'Inspect fetched candidates, then qualify the events that meet a lane.')
        return card

    return _mutate(p, change)


def fetch_many(p, rows, workers=DEFAULT_WORKERS):
    """Download independent sources in parallel, then merge on one thread."""
    pool = read(p / 'pool.json')
    jobs = []
    seen = set()
    results, errors = [], []
    for row in rows:
        if not row.get('url'):
            continue
        try:
            platform = _platform(pool, row.get('platform') or _guess_platform(row['url']))
            suffix = ''
            if row.get('start') is not None and row.get('end') is not None:
                suffix = f'#{float(row["start"]):g}-{float(row["end"]):g}'
            key = hashlib.sha256((canonical(row['url']) + suffix).encode()).hexdigest()[:16]
        except Exception as exc:
            errors.append({'url': row.get('url'), 'platform': row.get('platform'),
                           'error': str(exc)})
            continue
        if key in seen:
            continue
        seen.add(key)
        jobs.append({**row, 'platform': platform, 'id': key})
    workers = max(1, min(int(workers or DEFAULT_WORKERS), MAX_WORKERS))
    if jobs:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool_executor:
            futures = {
                pool_executor.submit(_acquire, p, job['url'], job['platform'],
                                     pool['category'], job.get('creator'), job.get('local'),
                                     job.get('start'), job.get('end')): job
                for job in jobs
            }
            for future in concurrent.futures.as_completed(futures):
                job = futures[future]
                try:
                    results.append(future.result())
                except Exception as exc:  # keep the rest of the batch alive
                    errors.append({'url': job['url'], 'platform': job['platform'],
                                   'error': str(exc)})

    def change(current):
        added = 0
        by_id = {c['id']: c for c in current['candidates']}
        for item in results:
            item['game'] = current.get('game')
            card = by_id.get(item['id'])
            if card:
                card.update({'file': item['file'], 'sha256': item['sha256'],
                             'duration': item.get('duration'),
                             'section': item.get('section'),
                             'width': item.get('width'), 'height': item.get('height'),
                             'updated_at': now()})
            else:
                platform = _platform(current, item['platform'])
                current['candidates'].append(_card(item, item['url'], platform,
                                                   current['category']))
                added += 1
        if results:
            _set_state(current, 'collecting',
                       'Inspect fetched candidates, then qualify the events that meet a lane.')
        return added

    added = _mutate(p, change) if results else 0
    return {'requested': len(jobs), 'added': added,
            'downloaded': len(results), 'errors': errors}


def _inspection_window(source, start, end):
    duration = float(source.get('duration') or 0)
    start = float(start if start is not None else 0)
    end = float(end if end is not None else min(duration, MAX_INSPECTION_SECONDS))
    if not 0 <= start < end <= duration + 0.1:
        raise ValueError('Inspect a real source window inside the file')
    if end - start > MAX_INSPECTION_SECONDS + 0.1:
        raise ValueError(f'Inspect at most {MAX_INSPECTION_SECONDS} seconds at a time')
    return start, end


def _build_evidence(p, card, source, start, end):
    """Generate the contact sheet and transcript for one candidate.

    Safe to run in a worker: it writes only inside its own evidence folder. The
    pool card is updated afterwards on the main thread.
    """
    import cv2
    import numpy as np

    start, end = _inspection_window(source, start, end)
    dest = p / 'evidence' / f'{card["id"]}-{start:g}-{end:g}'
    dest.mkdir(parents=True, exist_ok=True)
    excerpt = dest / 'excerpt.mp4'
    invoke([ROOT / 'runtime-bin/ffmpeg.exe', '-y', '-v', 'error', '-ss', start,
            '-t', end - start, '-i', source['file'], '-c:v', 'libx264',
            '-preset', 'fast', '-crf', '20', '-c:a', 'aac', excerpt])
    cap = cv2.VideoCapture(source['file'])
    sheet = np.zeros((720, 1280, 3), np.uint8)
    for i, t in enumerate(np.linspace(start + 0.05, end - 0.05, 16)):
        cap.set(cv2.CAP_PROP_POS_MSEC, float(t * 1000))
        ok, frame = cap.read()
        if not ok:
            cap.release()
            raise ValueError('Cannot decode source inspection frame')
        thumb = cv2.resize(frame, (320, 180))
        cv2.putText(thumb, f'{t:.1f}s', (8, 172), cv2.FONT_HERSHEY_SIMPLEX,
                    0.5, (0, 255, 255), 1)
        sheet[i // 4 * 180:(i // 4 + 1) * 180, i % 4 * 320:(i % 4 + 1) * 320] = thumb
    cap.release()
    cv2.imwrite(str(dest / 'frames.jpg'), sheet)
    with _ASR_LOCK:
        from speech_evidence import transcribe
        speech = transcribe(excerpt, int(end - start) + 1)
    write(dest / 'speech.json', speech)
    write(dest / 'inspection.json', {
        'source': source['id'], 'source_sha256': digest(source['file']),
        'start': start, 'end': end, 'generated_at': now(),
        'note': 'Machine evidence only; an agent must inspect the frames and '
                'verify the interpretation before qualifying the event.',
    })
    return {'id': card['id'], 'inspection': str(dest.relative_to(p)),
            'start': start, 'end': end, 'frames': str(dest / 'frames.jpg'),
            'speech': str(dest / 'speech.json'), 'segments': len(speech)}


def _apply_inspection(p, evidence):
    def change(pool):
        card = next((c for c in pool['candidates'] if c['id'] == evidence['id']), None)
        if not card:
            raise ValueError('Candidate disappeared: ' + evidence['id'])
        card['inspection'] = evidence['inspection']
        card['inspection_window'] = [evidence['start'], evidence['end']]
        card['inspected_at'] = now()
        if card['status'] == 'fetched':
            card['status'] = 'inspected'
        card['updated_at'] = now()
        return card
    return _mutate(p, change)


def inspect_candidate(p, candidate_id, start=None, end=None):
    pool = read(p / 'pool.json')
    card = next((c for c in pool['candidates'] if c['id'] == candidate_id), None)
    if not card:
        raise ValueError('Unknown candidate: ' + candidate_id)
    source = read(p / 'sources' / candidate_id / 'source.json')
    evidence = _build_evidence(p, card, source, start, end)
    _apply_inspection(p, evidence)
    return evidence


def inspect_many(p, ids=None, workers=DEFAULT_WORKERS, include_inspected=False,
                 limit=None):
    """Inspect fetched candidates in parallel (default 3 workers, max 4)."""
    pool = read(p / 'pool.json')
    wanted_ids = list(dict.fromkeys(ids or []))
    if wanted_ids:
        by_id = {c['id']: c for c in pool['candidates']}
        missing = [cid for cid in wanted_ids if cid not in by_id]
        if missing:
            raise ValueError('Unknown candidate id(s): ' + ', '.join(missing))
        cards = [by_id[cid] for cid in wanted_ids]
    else:
        wanted = ('fetched', 'inspected') if include_inspected else ('fetched',)
        cards = [c for c in pool['candidates'] if c.get('status') in wanted]
    if limit:
        cards = cards[:int(limit)]
    workers = max(1, min(int(workers or DEFAULT_WORKERS), MAX_WORKERS))
    results, errors = [], []
    if cards:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {}
            for card in cards:
                try:
                    source = read(p / 'sources' / card['id'] / 'source.json')
                except Exception as exc:
                    errors.append({'id': card['id'], 'error': str(exc)})
                    continue
                window = card.get('inspection_window') or [None, None]
                futures[executor.submit(_build_evidence, p, card, source,
                                        window[0], window[1])] = card['id']
            for future in concurrent.futures.as_completed(futures):
                cid = futures[future]
                try:
                    evidence = future.result()
                    _apply_inspection(p, evidence)
                    results.append(evidence)
                except Exception as exc:
                    errors.append({'id': cid, 'error': str(exc)})
    return {'inspected': len(results), 'workers': workers,
            'evidence': results, 'errors': errors}


def _allowed_types(pool):
    values = set()
    for fmt in format_registry.formats(category=pool['category'], status='active'):
        happening = (fmt.get('selection') or {}).get('happening') or {}
        values.update(str(t).lower() for t in happening.get('allowed_types') or [])
    return values


def _lane_formats(pool):
    return format_registry.formats(category=pool['category'], status='active')


def _source_path(p, cid):
    return p / 'sources' / cid / 'source.json'


def _update_source(p, cid, changes):
    path = _source_path(p, cid)
    source = read(path)
    source.update(changes)
    write(path, source)
    return source


def verify(p, candidate_id, provenance_type=None, provenance_evidence=None,
           game_evidence=None, content_type=None, streamer=None,
           reuse_basis=None, reuse_reference=None, face_camera=None,
           face_crop=None):
    """Record the source facts that later build gates already require."""
    pool = read(p / 'pool.json')
    card = next((c for c in pool['candidates'] if c['id'] == candidate_id), None)
    if not card:
        raise ValueError('Unknown candidate: ' + candidate_id)
    source = read(_source_path(p, candidate_id))
    changes = {}
    if provenance_type is not None or provenance_evidence is not None:
        value = str(provenance_type or (source.get('provenance') or {}).get('type') or '').lower()
        if value not in ALLOWED_PROVENANCE:
            raise ValueError('Provenance must be one of: ' + ', '.join(ALLOWED_PROVENANCE))
        evidence = str(provenance_evidence or (source.get('provenance') or {}).get('evidence') or '').strip()
        if not evidence:
            raise ValueError('Record the actual provenance evidence')
        changes['provenance'] = {'type': value, 'evidence': evidence}
    if game_evidence is not None:
        evidence = str(game_evidence).strip()
        if not evidence:
            import games
            raise ValueError(f'Record what in the frames proves this is {games.label(source.get("game") or games.default())}')
        import games
        game = games.canonical(source.get('game') or games.default())
        changes['game_verification'] = {'status': 'verified', 'game': game,
                                        'evidence': evidence}
    if content_type is not None:
        value = str(content_type).strip().lower()
        if value not in ALLOWED_CONTENT_TYPES:
            raise ValueError('content_type must be one of: ' + ', '.join(ALLOWED_CONTENT_TYPES))
        changes['content_type'] = value
    if streamer is not None:
        changes['streamer'] = bool(streamer)
    if reuse_basis is not None or reuse_reference is not None:
        basis = str(reuse_basis or (source.get('reuse_basis') or {}).get('type') or '').strip().lower()
        reference = str(reuse_reference or (source.get('reuse_basis') or {}).get('reference') or '').strip()
        if basis in ('', 'unknown'):
            raise ValueError('Record the real editorial reuse basis; do not invent permission')
        if not reference:
            raise ValueError('Record the reuse reference')
        changes['reuse_basis'] = {'type': basis, 'reference': reference}
    if face_camera is not None:
        streamer_value = bool(streamer) if streamer is not None else source.get('streamer')
        if streamer_value is False and face_camera:
            raise ValueError('A non-streamer source cannot have a facecam')
        changes['face_camera'] = bool(face_camera)
        if face_camera:
            if not face_crop:
                raise ValueError('Facecam sources need the inspected crop rectangle')
            crop = [int(v) for v in face_crop]
            x, y, w, h = crop
            if min(w, h) <= 0 or x < 0 or y < 0 or x + w > source['width'] or y + h > source['height']:
                raise ValueError('face_crop is outside the source frame')
            changes['face_crop'] = crop
        else:
            changes['face_crop'] = None
    elif face_crop is not None:
        raise ValueError('Pass --face-camera with --face-crop')
    if not changes:
        raise ValueError('Record at least one verified source fact')
    merged = {**source, **changes}
    ready, missing = source_ready(merged)

    def change(current):
        item = next(c for c in current['candidates'] if c['id'] == candidate_id)
        item.update(_source_facts(merged))
        item['face_camera'] = merged.get('face_camera')
        item['face_crop'] = merged.get('face_crop')
        item['updated_at'] = now()
        return item
    _update_source(p, candidate_id, changes)
    card = _mutate(p, change)
    return {'candidate': card, 'source_ready': ready, 'missing': missing}


def tag(p, candidate_id, event_type=None, onset=None, action=None,
        consequence=None, payoff=None, cuts=None, tags=None, score=None,
        status=None, rejection='', story=None, lesson=None, event_key=None, notes=None):
    """Record the observed event; `qualified` is the only state that plans."""
    pool = read(p / 'pool.json')
    card = next((c for c in pool['candidates'] if c['id'] == candidate_id), None)
    if not card:
        raise ValueError('Unknown candidate: ' + candidate_id)
    if not card.get('inspection'):
        raise ValueError('Inspect the candidate before tagging it')
    source_path = _source_path(p, candidate_id)
    if source_path.is_file():
        source = read(source_path)
        card.update(_source_facts(source))
        card['face_camera'] = source.get('face_camera')
        card['face_crop'] = source.get('face_crop')
    value = str(status or '').strip().lower()
    if value and value not in ('qualified', 'rejected', 'inspected'):
        raise ValueError('status must be qualified, rejected or inspected')
    if value == 'rejected':
        reason = str(rejection or '').strip()
        if not reason:
            raise ValueError('Record why the event was rejected')
        card.update(status='rejected', rejection=reason, updated_at=now())
        return _commit_tag(p, card)

    changes = {}
    if event_type is not None:
        event_type = str(event_type).strip().lower()
        allowed = _allowed_types(pool)
        if allowed and '*' not in allowed and event_type not in allowed:
            raise ValueError(f'Unknown happening type {event_type!r}; use one of: '
                             + ', '.join(sorted(allowed)))
        changes['type'] = event_type
    for name, val in (('onset', onset), ('action', action), ('consequence', consequence)):
        if val is not None:
            changes[name] = str(val).strip()
    if tags is not None:
        card['tags'] = sorted({str(t).strip().lower() for t in tags if str(t).strip()})
    if event_key is not None:
        card['event_key'] = str(event_key).strip() or None
    if notes is not None:
        card['notes'] = str(notes).strip()
    if score is not None:
        score = int(score)
        if not 0 <= score <= 30:
            raise ValueError('editorial_score must be 0–30')
        card['editorial_score'] = score
    if cuts is not None:
        cuts = [[float(a), float(b)] for a, b in cuts]
        if any(not 0 <= a < b <= float(card['duration']) + 0.1 for a, b in cuts):
            raise ValueError('cuts must stay inside the source file')
        card['cuts'] = cuts
    if payoff is not None:
        a, b = (float(payoff[0]), float(payoff[1]))
        length = sum(b - a for a, b in card['cuts']) if card.get('cuts') else (
            (card.get('inspection_window') or [0, card['duration']])[1]
            - (card.get('inspection_window') or [0, card['duration']])[0])
        if not 0 <= a < b <= length + 0.05:
            raise ValueError('payoff_window must sit inside the edited cut')
        card['payoff_window'] = [a, b]
    if story:
        card['story'] = {k: str(story.get(k) or '').strip()
                         for k in ('claim', 'setup', 'turn', 'consequence')}
    if lesson:
        card['lesson'] = {k: str(lesson.get(k) or '').strip()
                          for k in ('kind', 'learned', 'how', 'result')}
    card['event'] = {**card.get('event', {}), **changes}
    card['updated_at'] = now()

    if value == 'qualified':
        problems = _qualify_problems(pool, card)
        if problems:
            raise ValueError('Cannot qualify this candidate: ' + '; '.join(problems))
        card['status'] = 'qualified'
        card['rejection'] = ''
    elif value in ('rejected', 'inspected'):
        card['status'] = value
    return _commit_tag(p, card)


def _commit_tag(p, card):
    def change(pool):
        for index, item in enumerate(pool['candidates']):
            if item['id'] == card['id']:
                pool['candidates'][index] = card
                break
        qualified = sum(c.get('status') == 'qualified' for c in pool['candidates'])
        _set_state(pool, 'collecting',
                   f'{qualified} qualified candidate(s); run plan to allocate lanes.')
        return card
    return _mutate(p, change)


def _qualify_problems(p, card):
    problems = []
    event = card.get('event') or {}
    allowed = _allowed_types(p)
    if not event.get('type'):
        problems.append('observed happening type')
    elif allowed and '*' not in allowed and event['type'] not in allowed:
        problems.append('happening type outside the lane contract')
    if not event.get('consequence'):
        problems.append('observed consequence')
    if not card.get('cuts'):
        problems.append('source cuts')
    if not card.get('payoff_window'):
        problems.append('payoff window')
    if card.get('editorial_score') is None:
        problems.append('editorial score')
    else:
        minimum = int(read(ROOT / 'top5' / 'settings.json').get('min_editorial_score', 21))
        if card['editorial_score'] < minimum:
            problems.append(f'editorial score below {minimum}')
    if card.get('face_camera') is None:
        problems.append('face_camera true/false observed from frames')
    if card.get('face_camera'):
        crop = card.get('face_crop')
        if not crop:
            problems.append('facecam crop')
        else:
            x, y, w, h = [int(v) for v in crop]
            if min(w, h) <= 0 or x < 0 or y < 0 or x + w > card['width'] or y + h > card['height']:
                problems.append('facecam crop outside the frame')
    if not card.get('source_ready'):
        problems.append('unverified source: ' + ', '.join(card.get('source_missing') or []))
    return problems


def _historical_identities():
    events, urls, hashes = set(), set(), set()
    for row in history().get('episodes', []):
        for moment in row.get('moments') or []:
            if moment.get('event_key'):
                events.add(moment['event_key'])
        for source in row.get('sources') or []:
            if source.get('url'):
                try:
                    urls.add(canonical(source['url']))
                except ValueError:
                    pass
            if source.get('sha256'):
                hashes.add(source['sha256'])
    return events, urls, hashes


def _rejected_identities():
    try:
        import rejections
        rows = rejections.load()['rejections']
    except Exception:
        rows = []
    urls, hashes, events = set(), set(), set()
    for row in rows:
        if row.get('status', 'rejected') != 'rejected':
            continue
        if row.get('url_key'):
            urls.add(row['url_key'])
        if row.get('sha256'):
            hashes.add(row['sha256'])
        if row.get('event_key'):
            events.add(row['event_key'])
    return urls, hashes, events


def _event_key(card):
    return card.get('event_key') or card['id']


def _url_key(card):
    try:
        return canonical(card.get('url')) if card.get('url') else None
    except ValueError:
        return None


def _window_anchor(card):
    """The moment freshness is judged: discovery, not build time.

    A lead that was inside 3–24 h when it was found is still honest evidence
    after the review finishes. `discovered_at` comes from the findings ledger;
    older cards that predate it fall back to when the media was acquired.
    """
    for name in ('discovered_at', 'added_at'):
        value = card.get(name)
        if not value:
            continue
        try:
            stamp = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        except ValueError:
            continue
        if stamp.tzinfo is not None:
            return stamp.astimezone(timezone.utc)
    return None


def _inside_window(pool, card, at):
    if not pool.get('enforce_window'):
        return True
    low, high = pool.get('window_hours') or [0, 10 ** 9]
    grace = float(pool.get('review_grace_hours', REVIEW_GRACE_HOURS))
    anchor = _window_anchor(card)
    judged = at
    if anchor is not None:
        if at is not None and (at - anchor).total_seconds() / 3600 > grace:
            return False
        judged = anchor
    age = age_hours(card.get('published_at'), judged)
    return age is not None and float(low) <= age <= float(high)


def _lane_eligible(pool, card, fmt, at, include_stale, historic, rejected):
    if card.get('status') != 'qualified':
        return False, 'not qualified'
    key = _event_key(card)
    if key in historic[0] or _url_key(card) in historic[1] \
            or card.get('sha256') in historic[2]:
        return False, 'already used in published history'
    if key in rejected[2] or card.get('sha256') in rejected[1] \
            or _url_key(card) in rejected[0]:
        return False, 'in the user-rejection ledger'
    if not include_stale and not _inside_window(pool, card, at):
        return False, 'outside the planning window'
    happening = (fmt.get('selection') or {}).get('happening') or {}
    allowed = {str(t).lower() for t in happening.get('allowed_types') or []}
    event = card.get('event') or {}
    if allowed and '*' not in allowed and str(event.get('type') or '').lower() not in allowed:
        return False, 'happening type not allowed in this lane'
    if not event.get('consequence'):
        return False, 'no observed consequence'
    cuts = card.get('cuts') or []
    if not cuts:
        return False, 'no selected cuts'
    # Runtime is a guide, not a lane filter: a longer or shorter take is fine as
    # long as the whole event (setup, turn, consequence) fits inside the cut.
    if fmt['engine'] == 'listicle':
        story = card.get('story') or {}
        if not all(story.get(k) for k in ('claim', 'setup', 'turn', 'consequence')):
            return False, 'missing a five-things micro-story'
    if fmt.get('content_type') == 'five_things':
        lesson = card.get('lesson') or {}
        kinds = set((((fmt.get('selection') or {}).get('lesson') or {})
                     .get('kinds')) or ['mechanic', 'setting', 'tip', 'system'])
        if not all(lesson.get(k) for k in ('kind', 'learned', 'how', 'result')):
            return False, 'missing a transferable lesson'
        if str(lesson.get('kind')).lower() not in kinds:
            return False, 'lesson kind is not a mechanic/setting/tip/system'
    return True, ''


def _cards_ready(pool, cards, fmt, at, include_stale, historic, rejected):
    ready, why = [], {}
    for card in cards:
        ok, reason = _lane_eligible(pool, card, fmt, at, include_stale, historic, rejected)
        if ok:
            ready.append(card)
        elif reason != 'not qualified':
            why[reason] = why.get(reason, 0) + 1
    ready.sort(key=lambda c: (-int(c.get('editorial_score') or 0),
                              -int((c.get('traction') or {}).get('views') or 0),
                              c.get('published_at') or ''))
    return ready, why


def _take(cards, count, claimed, seen_events):
    picked = []
    for card in cards:
        if len(picked) == count:
            break
        if card['id'] in claimed:
            continue
        key = _event_key(card)
        if key in seen_events:
            continue
        picked.append(card)
        seen_events.add(key)
    return picked


def _plan_ids():
    return datetime.now(timezone.utc).strftime('plan-%Y%m%d-%H%M%S')


def plan(p, outputs=None, include_stale=False, at=None):
    """Allocate distinct events to active format lanes without padding."""
    pool = read(p / 'pool.json')
    at = at or datetime.now(timezone.utc)
    lanes = _lane_formats(pool)
    if not lanes:
        info = adapter(pool['category'])
        detail = ('No active format exists for ' + pool['category']
                  + (': ' + info['blocked_reason'] if info.get('blocked_reason') else ''))
        result = {'pool': pool['id'], 'category': pool['category'], 'ready': 0,
                  'blocked': 0, 'generated_at': now(),
                  'include_stale': bool(include_stale),
                  'outputs_requested': list(outputs or []),
                  'lanes': [], 'plans': [], 'next_scope': '', 'detail': detail}
        _mutate(p, lambda current: _write_plan(current, result))
        return result

    if outputs:
        requested = []
        for name in outputs:
            fmt = format_registry.get(name)
            if fmt['category'] != pool['category']:
                raise ValueError(f'{fmt["id"]} belongs to {fmt["category"]}, not {pool["category"]}')
            if fmt['status'] != 'active':
                raise ValueError(f'{fmt["label"]} is not active: {fmt.get("blocked_reason")}')
            if fmt['id'] not in [lane['id'] for lane in lanes]:
                raise ValueError(f'{fmt["id"]} has no active lane here')
            if fmt['id'] not in [row['id'] for row in requested]:
                requested.append(fmt)
    else:
        requested = lanes

    historic = _historical_identities()
    rejected = _rejected_identities()
    cards = [c for c in pool['candidates'] if c.get('status') == 'qualified']
    claimed = set()
    seen_events = set()
    base = _plan_ids()
    plans = []
    lane_rows = []
    for index, fmt in enumerate(requested):
        ready, why = _cards_ready(pool, cards, fmt, at, include_stale,
                                  historic, rejected)
        need = int((fmt.get('selection') or {}).get('count') or 1)
        trial_events = set(seen_events)
        picked = _take(ready, need, claimed, trial_events)
        status = 'ready' if len(picked) == need else 'blocked'
        reason = ''
        if status == 'blocked':
            reason = f'insufficient supply: need {need}, found {len(picked)} usable'
            if why:
                reason += ' (' + ', '.join(f'{k}: {v}' for k, v in sorted(why.items())) + ')'
        else:
            claimed.update(c['id'] for c in picked)
            seen_events = trial_events
        plans.append({
            'id': f'{base}-{index + 1}-{fmt["id"]}',
            'format': fmt['id'], 'label': fmt['label'], 'engine': fmt['engine'],
            'need': need, 'supply': len(ready), 'status': status,
            'reason': reason,
            'candidates': [c['id'] for c in picked] if status == 'ready' else [],
            'partial': [c['id'] for c in picked] if status != 'ready' else [],
            'events': [_event_key(c) for c in picked] if status == 'ready' else [],
            'created_at': now(),
        })
        lane_rows.append({'format': fmt['id'], 'label': fmt['label'],
                          'need': need, 'supply': len(ready), 'status': status,
                          'reason': reason})

    ready_plans = [row for row in plans if row['status'] == 'ready']
    blocked = [row for row in plans if row['status'] == 'blocked']
    next_scope = ''
    if not ready_plans and cards:
        single = next((fmt for fmt in lanes if fmt['engine'] == 'single'), None)
        if single:
            ready, _ = _cards_ready(pool, cards, single, at, include_stale,
                                    historic, rejected)
            if ready:
                next_scope = (f'Make one {single["label"].lower()} from the strongest '
                              'available event instead of padding a larger format.')
        if not next_scope:
            need = int((lanes[0].get('selection') or {}).get('count') or 1)
            next_scope = (f'Add {max(0, need - len(cards))} more qualified event(s); '
                          'do not pad a lane.')
    result = {
        'pool': pool['id'], 'category': pool['category'],
        'generated_at': now(), 'include_stale': bool(include_stale),
        'outputs_requested': [fmt['id'] for fmt in requested],
        'ready': len(ready_plans), 'blocked': len(blocked),
        'lanes': lane_rows, 'plans': plans, 'next_scope': next_scope,
        'detail': (f'{len(ready_plans)} ready, {len(blocked)} blocked; '
                   + (next_scope or 'build each ready plan from its assigned distinct events.')),
    }
    # A shortfall is evidence only when every source method was actually run.
    # Unchecked methods are reported with the plan so a lane cannot be called
    # supply-blocked on one page of one source.
    cover = coverage_ledger.summary()
    result['coverage'] = {'required': cover['required'], 'checked': cover['checked'],
                          'gaps': cover['gaps']}
    result['coverage_gaps'] = cover['pending']
    if blocked and cover['gaps']:
        result['detail'] += (f' Coverage unproven: {cover["gaps"]} of '
                             f'{cover["required"]} source methods are unchecked.')
    _mutate(p, lambda current: _write_plan(current, result))
    return result


def _write_plan(pool, result):
    pool['plans'] = result['plans']
    pool['plan'] = {key: result[key] for key in
                    ('generated_at', 'outputs_requested', 'ready', 'blocked',
                     'next_scope', 'include_stale')}
    pool['plan']['coverage'] = result.get('coverage')
    if result['ready']:
        _set_state(pool, 'planned', result['detail'],
                   ready_plans=[row['id'] for row in result['plans']
                                if row['status'] == 'ready'])
    elif (result.get('coverage') or {}).get('gaps'):
        # A blocked lane is not a supply answer while methods are unrun.
        _set_state(pool, 'needs_coverage', result['detail'])
    elif pool['candidates']:
        _set_state(pool, 'needs_supply', result['detail'])
    else:
        _set_state(pool, 'collecting', result['detail'])
    write(POOLS / pool['id'] / 'plan.json', result)
    return result


def handoff_plan(p, plan_id=None):
    """Write the editable work order for one ready plan.

    This is the bridge from research to production: it names the exact local
    files, cuts and observed events, while leaving narration, names, theme fit
    and platform coverage to the editor and the existing build gates.
    """
    pool = read(p / 'pool.json')
    plans = [row for row in pool.get('plans') or [] if row.get('status') == 'ready']
    if plan_id:
        plan = next((row for row in plans if row.get('id') == plan_id), None)
        if not plan:
            raise ValueError('No ready plan with that id: ' + str(plan_id))
    elif plans:
        plan = plans[0]
    else:
        raise ValueError('This pool has no ready plan; run pool plan and resolve the shortfall first')
    cards = {c['id']: c for c in pool['candidates']}
    chosen = [cards[cid] for cid in plan['candidates']]
    rows = []
    for index, card in enumerate(chosen, start=1):
        rows.append({
            'order': index,
            'candidate': card['id'],
            'creator': card.get('creator'),
            'url': card.get('url'),
            'source_receipt': str(_source_path(p, card['id'])),
            'file': card.get('file'),
            'sha256': card.get('sha256'),
            'duration': card.get('duration'),
            'published_at': card.get('published_at'),
            'discovered_at': card.get('discovered_at'),
            'cuts': card.get('cuts'),
            'payoff_window': card.get('payoff_window'),
            'event_key': _event_key(card),
            'event': card.get('event'),
            'story': card.get('story'),
            'lesson': card.get('lesson'),
            'editorial_score': card.get('editorial_score'),
            'inspection': str(p / card['inspection']) if card.get('inspection') else None,
            'face_camera': card.get('face_camera'),
            'face_crop': card.get('face_crop'),
        })
    result = {
        'pool': pool['id'], 'request': pool.get('request'),
        'plan': plan['id'], 'format': plan['format'], 'engine': plan['engine'],
        'need': plan['need'], 'candidates': rows,
        'note': ('Pool plan only. Narration, names, theme fit and platform research '
                 'coverage are still written by the editor. Every validate/build/'
                 'review gate remains authoritative.'),
        'next': {
            'top5': 'Create or resume the episode, import these five source receipts and '
                    'observed cuts, write each name/narration/theme_fit, then validate, build and review.',
            'listicle': 'Create the five-things episode, import these five lesson cards, '
                        'write the continuous script with a lesson and action/result sync per item, '
                        'then validate the lesson/story/cut/sync gates, build and review.',
            'single': 'Create a single-clip batch, import this receipt and cut, write the '
                      'opening summary or native_only, then validate, preview, render and review.',
        }.get(plan['engine'], 'Use the format contract and the existing build gates.'),
    }
    dest = p / f'handoff-{plan["id"]}.json'
    write(dest, result)
    lines = [f'POOL PLAN HANDOFF — {pool["id"]} / {plan["id"]}',
             f'Format: {plan["label"]} ({plan["format"]})',
             f'Request: {pool.get("request")}', '']
    for row in rows:
        lines.append(f'{row["order"]}. {row["creator"]} — {row["url"]}')
        lines.append(f'   file: {row["file"]}')
        lines.append(f'   cuts: {row["cuts"]} payoff: {row["payoff_window"]} '
                     f'score: {row["editorial_score"]} event: {row["event_key"]}')
        event = row['event'] or {}
        lines.append(f'   observed: {event.get("onset")} -> {event.get("action")} '
                     f'-> {event.get("consequence")}')
        if row['inspection']:
            lines.append(f'   evidence: {row["inspection"]}')
        if row['story']:
            lines.append(f'   story: {row["story"]}')
        if row['lesson']:
            lines.append(f'   lesson: {row["lesson"]}')
    lines += ['', 'NEXT: ' + result['next'], '', result['note']]
    text = p / f'handoff-{plan["id"]}.txt'
    text.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return {'plan': plan['id'], 'format': plan['format'], 'handoff': str(text),
            'manifest': str(dest)}


def acquisition_audit(pool):
    """Discovered findings versus media actually acquired, per method.

    The coverage ledger proves a method was searched. This proves whether any of
    that method's findings became reviewable media. A checked method with zero
    captures is an acquisition gap, not a source shortage, and it is reported as
    such instead of quietly leaving the method out of the pool.
    """
    import discovery

    now = datetime.now(timezone.utc)
    rows = {}
    for finding in discovery.distinct():
        key = f"{finding['platform']}/{finding['method']}"
        row = rows.setdefault(key, {'method': key, 'findings': 0, 'urls': set(),
                                    'newest': None})
        row['findings'] += 1
        at = finding.get('at')
        if at:
            try:
                age = (now - datetime.fromisoformat(at)).total_seconds() / 3600
                row['newest'] = age if row['newest'] is None else min(row['newest'], age)
            except ValueError:
                pass
        try:
            row['urls'].add(canonical(finding['url']))
        except Exception:
            continue
    fetched = set()
    for card in pool.get('candidates') or []:
        try:
            fetched.add(canonical(card['url']))
        except Exception:
            continue
    result = []
    for key in sorted(rows):
        row = rows[key]
        captured = len(row['urls'] & fetched)
        result.append({'method': key, 'findings': row['findings'],
                       'captured': captured,
                       'newest_finding_age_hours': (round(row['newest'], 1)
                                                    if row['newest'] is not None else None),
                       'state': 'ok' if captured else 'never_acquired'})
    return result


def status(p, write_progress=True):
    """Coverage by lane, available supply and the latest plan."""
    pool = read(p / 'pool.json')
    at = datetime.now(timezone.utc)
    historic = _historical_identities()
    rejected = _rejected_identities()
    cards = pool.get('candidates') or []
    lanes = _lane_formats(pool)
    rows = []
    for fmt in lanes:
        ready, why = _cards_ready(pool, [c for c in cards if c.get('status') == 'qualified'],
                                  fmt, at, False, historic, rejected)
        need = int((fmt.get('selection') or {}).get('count') or 1)
        rows.append({'format': fmt['id'], 'label': fmt['label'], 'need': need,
                     'supply': len(ready), 'state': 'ready' if len(ready) >= need else 'short',
                     'shortfall_reasons': why})
    stale = [c['id'] for c in cards if c.get('status') == 'qualified'
             and not _inside_window(pool, c, at)]
    result = {
        'pool': pool['id'], 'category': pool['category'], 'request': pool.get('request'),
        'window_hours': pool.get('window_hours'),
        'candidates': len(cards),
        'by_status': {name: sum(c.get('status') == name for c in cards)
                      for name in CARD_STATUSES},
        'source_ready': sum(bool(c.get('source_ready')) for c in cards),
        'acquisition': acquisition_audit(pool),
        'stale_qualified': stale,
        'lanes': rows,
        'plans': pool.get('plans') or [],
        'state': pool.get('state') or {},
        'paths': {'pool': str(p / 'pool.json'), 'plan': str(p / 'plan.json'),
                  'sources': str(p / 'sources'), 'evidence': str(p / 'evidence')},
    }
    if write_progress:
        write(p / 'progress.json', result)
    return result


def brief_lines(limit=3):
    """Compact pool state for `top5.py brief`; never raises."""
    try:
        paths = sorted(POOLS.glob('*/pool.json'))
    except OSError:
        return []
    rows = []
    for path in paths:
        try:
            pool = read(path)
            p = path.parent
            cards = pool.get('candidates') or []
            qualified = sum(c.get('status') == 'qualified' for c in cards)
            ready = sum(row.get('status') == 'ready' for row in pool.get('plans') or [])
            blocked = sum(row.get('status') == 'blocked' for row in pool.get('plans') or [])
            rows.append((pool.get('updated_at') or '', pool.get('id'), p, cards,
                         qualified, ready, blocked, pool.get('state') or {}))
        except Exception:
            continue
    lines = []
    for _, ident, p, cards, qualified, ready, blocked, state in sorted(
            rows, key=lambda row: (row[0], row[1]), reverse=True)[:limit]:
        lines.append(f'Candidate pool {ident}: {len(cards)} fetched, {qualified} qualified; '
                     f'plans {ready} ready / {blocked} blocked; state {state.get("status", "unknown")}.')
        lines.append(f'  Pool: {p / "pool.json"} | Next: {state.get("detail", "")}')
    if rows:
        cover = coverage_ledger.summary()
        lines.append(f'Source coverage: {cover["checked"]}/{cover["required"]} methods checked; '
                     + ('no method is unchecked.' if not cover['gaps']
                        else f'{cover["gaps"]} unchecked: ' + '; '.join(cover['pending'])))
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    new = sub.add_parser('new')
    new.add_argument('pool')
    new.add_argument('--request', required=True)
    new.add_argument('--category', default='gaming')
    new.add_argument('--window', nargs=2, type=float)

    for name in ('fetch', 'add'):
        fetch = sub.add_parser(name)
        fetch.add_argument('pool')
        fetch.add_argument('--url', action='append', default=[])
        fetch.add_argument('--platform')
        fetch.add_argument('--creator')
        fetch.add_argument('--local')
        fetch.add_argument('--file', help='Text file with one URL per line')
        fetch.add_argument('--from-json', help='JSON list of {url, platform, creator}')
        fetch.add_argument('--candidates', help='A candidates.json from top5.py research')
        fetch.add_argument('--workers', type=int, default=DEFAULT_WORKERS)
        fetch.add_argument('--section',
                           help='START-END seconds; fetch only that window of a long '
                                'stream instead of the whole file')

    inspect = sub.add_parser('inspect')
    inspect.add_argument('pool')
    inspect.add_argument('--id', action='append', default=[])
    inspect.add_argument('--all', action='store_true')

    verify_cmd = sub.add_parser('verify')
    verify_cmd.add_argument('pool')
    verify_cmd.add_argument('--id', required=True)
    verify_cmd.add_argument('--provenance-type')
    verify_cmd.add_argument('--provenance-evidence')
    verify_cmd.add_argument('--game-evidence')
    verify_cmd.add_argument('--content-type')
    verify_cmd.add_argument('--streamer', action=argparse.BooleanOptionalAction)
    verify_cmd.add_argument('--reuse-basis')
    verify_cmd.add_argument('--reuse-reference')
    verify_cmd.add_argument('--face-camera', action=argparse.BooleanOptionalAction)
    verify_cmd.add_argument('--face-crop', nargs=4, type=int)

    tag_cmd = sub.add_parser('tag')
    tag_cmd.add_argument('pool')
    tag_cmd.add_argument('--id', required=True)
    tag_cmd.add_argument('--event-type')
    tag_cmd.add_argument('--onset')
    tag_cmd.add_argument('--action')
    tag_cmd.add_argument('--consequence')
    tag_cmd.add_argument('--payoff', nargs=2, type=float)
    tag_cmd.add_argument('--cuts', nargs=2, type=float, action='append')
    tag_cmd.add_argument('--tags')
    tag_cmd.add_argument('--score', type=int)
    tag_cmd.add_argument('--status', choices=['qualified', 'rejected', 'inspected'])
    tag_cmd.add_argument('--reject')
    tag_cmd.add_argument('--story-json')
    tag_cmd.add_argument('--lesson-json')
    tag_cmd.add_argument('--event-key')
    tag_cmd.add_argument('--notes')

    plan_cmd = sub.add_parser('plan')
    plan_cmd.add_argument('pool')
    plan_cmd.add_argument('--outputs', help='Comma-separated format ids or aliases')
    plan_cmd.add_argument('--include-stale', action='store_true')

    status_cmd = sub.add_parser('status')
    status_cmd.add_argument('pool')

    handoff = sub.add_parser('handoff')
    handoff.add_argument('pool')
    handoff.add_argument('--plan')

    args = parser.parse_args()
    if args.command == 'new':
        print(json.dumps({'pool': new_pool(args.pool, args.request, args.category,
                                           args.window)}, indent=2))
        return
    p = folder(args.pool)
    if args.command in ('fetch', 'add'):
        section = {}
        if args.section:
            try:
                first, last = args.section.replace(':', '-').split('-')
                section = {'start': float(first), 'end': float(last)}
            except ValueError:
                raise SystemExit('--section must look like 3600-3780 (seconds)')
        rows = [{'url': url, 'platform': args.platform, 'creator': args.creator,
                 'local': args.local, **section} for url in args.url]
        if args.file:
            for line in Path(args.file).read_text(encoding='utf-8').splitlines():
                line = line.strip()
                if line and not line.startswith('#'):
                    rows.append({'url': line, 'platform': args.platform,
                                 'creator': args.creator, **section})
        if args.from_json:
            rows.extend(json.loads(Path(args.from_json).read_text(encoding='utf-8-sig')))
        if args.candidates:
            payload = json.loads(Path(args.candidates).read_text(encoding='utf-8-sig'))
            rows.extend(payload.get('candidates') or payload.get('leads') or payload)
        if not rows:
            raise SystemExit('Provide --url, --file, --from-json or --candidates')
        print(json.dumps(fetch_many(p, rows, args.workers), indent=2))
        return
    if args.command == 'inspect':
        print(json.dumps(inspect_many(p, args.id, include_inspected=args.all),
                         indent=2))
        return
    if args.command == 'verify':
        crop = args.face_crop
        print(json.dumps(verify(p, args.id, args.provenance_type,
                                args.provenance_evidence, args.game_evidence,
                                args.content_type, args.streamer,
                                args.reuse_basis, args.reuse_reference,
                                args.face_camera, crop), indent=2))
        return
    if args.command == 'tag':
        story = read(args.story_json) if args.story_json else None
        lesson = read(args.lesson_json) if args.lesson_json else None
        print(json.dumps(tag(p, args.id, args.event_type, args.onset, args.action,
                             args.consequence, args.payoff, args.cuts,
                             args.tags.split(',') if args.tags else None,
                             args.score, args.status, args.reject or '', story,
                             lesson, args.event_key, args.notes), indent=2))
        return
    if args.command == 'plan':
        outputs = [x.strip() for x in args.outputs.split(',')] if args.outputs else None
        print(json.dumps(plan(p, outputs, args.include_stale), indent=2))
        return
    if args.command == 'handoff':
        print(json.dumps(handoff_plan(p, args.plan), indent=2))
        return
    print(json.dumps(status(p), indent=2))


if __name__ == '__main__':
    main()
