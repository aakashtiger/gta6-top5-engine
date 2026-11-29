"""Review copies: watch a whole source fast, before any production download.

The rule this module implements: locating is visual, cheap and complete;
qualification is frame-level, at full quality, only for the finalist.

For one source it makes a *review copy* — a low-resolution file of the whole
video plus its audio and a transcript — and derives a silent 5 fps proxy that is
watched at 12x real time. Five frames a second is 1-in-12 of a 60 fps upload and
is enough to see an unbroken take resolve; a 30-minute highlight is two minutes
of viewing, a six-hour VOD is half an hour, once.

Audio, chapters, captions, comments and markers are accelerators. None of them
is required for coverage: a video with no transcript and no markers is still
watched end to end, because the proxy never depends on them.

A finalist is the only thing that gets a 1080p window, and that stays where it
already was: `content_pool.fetch ... --section START-END`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from workspace import ROOT

SCANS = ROOT / 'outputs' / 'scan'
QUEUE = ROOT / 'data' / 'review-queue.json'

REVIEW_FPS = 5          # 1-in-12 of a 60 fps source, absolute so 30 fps is not halved
PROXY_HEIGHT = 360
PROXY_SMALL_HEIGHT = 480   # under an hour, keep a little more detail
LONG_SOURCE_SECONDS = 3600
MAX_PROXY_BYTES = 3 * 1024 * 1024 * 1024

# Auto-captions cover most talk videos for free. Local ASR is the fallback for
# sources that ship none; it is bounded because a six-hour transcribe is not a
# review step, it is an overnight job.
ASR_MAX_SECONDS = 1800
ASR_CHUNK_SECONDS = 300

REVIEW_METHODS = {
    'youtube/long_form': 'youtube',
    'youtube/live': 'youtube',
    'youtube/shorts': 'youtube',
    'twitch/vod_list': 'twitch',
    'twitch/clip_pages': 'twitch',
    'twitch/vod_clips': 'twitch',
    'twitch/live': 'twitch',
    'x/status_links': 'x',
    'reddit/post_links': 'reddit',
}
DATE_FIELDS = ('published_at', 'publish_date', 'uploaded_at', 'upload_date',
               'created_at', 'utc_start', 'started_at', 'start_time', 'date')


def _now():
    return datetime.now(timezone.utc).isoformat()


def _ffmpeg():
    binary = ROOT / 'runtime-bin' / 'ffmpeg.exe'
    if binary.is_file():
        return str(binary)
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def _run(args, timeout=3600):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or 'ffmpeg failed').strip()[-800:])
    return result


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')


def _read(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}


def key(url):
    return hashlib.sha256(str(url).strip().encode()).hexdigest()[:16]


def proxy_video(source, out, fps=REVIEW_FPS, height=PROXY_HEIGHT):
    """A silent 5 fps review proxy: the whole video, watchable at 12x."""
    _run([_ffmpeg(), '-y', '-v', 'error', '-i', str(source),
          '-vf', f'fps={fps},scale=-2:{int(height)}:flags=fast_bilinear',
          '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '30',
          '-pix_fmt', 'yuv420p', str(out)])
    return str(out)


def audio_track(source, out):
    """Mono, small, and honest enough to hear native game audio versus a bed."""
    _run([_ffmpeg(), '-y', '-v', 'error', '-i', str(source), '-vn',
          '-ac', '1', '-ar', '22050', '-c:a', 'aac', '-b:a', '48k', str(out)])
    return str(out)


def delta_track(proxy):
    """Per-frame visual change, a hint for the eye and never a verdict.

    Mean absolute difference on a 64x36 grey copy of each proxy frame. It says
    "something moved here"; it cannot say whether the change is a consequence.
    """
    raw = subprocess.run([_ffmpeg(), '-v', 'error', '-i', str(proxy),
                          '-vf', 'scale=64:36,format=gray', '-f', 'rawvideo',
                          '-pix_fmt', 'gray', '-'],
                         capture_output=True, check=True).stdout
    frames = np.frombuffer(raw, dtype=np.uint8)
    if frames.size % (64 * 36):
        frames = frames[:frames.size - frames.size % (64 * 36)]
    frames = frames.reshape(-1, 36, 64).astype(np.int16)
    if len(frames) < 2:
        return []
    change = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2)) / 255.0
    return [round(float(value), 4) for value in change]


def hints(delta, fps=REVIEW_FPS, count=8, gap_seconds=12.0):
    """Where change concentrates, spaced out. Times only; no claim about meaning."""
    if not delta:
        return []
    order = sorted(range(len(delta)), key=lambda index: delta[index], reverse=True)
    picked = []
    gap = max(1, int(round(gap_seconds * fps)))
    for index in order:
        if all(abs(index - other) >= gap for other in picked):
            picked.append(index)
        if len(picked) >= count:
            break
    rows = [{'at': round((index + 1) / fps, 2), 'change': delta[index]}
            for index in sorted(picked)]
    return rows


def _parse_date(value):
    text = str(value or '').strip()
    if not text:
        return None
    try:
        stamp = datetime.fromisoformat(text.replace('Z', '+00:00'))
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    for pattern in ('%Y-%m-%dT%H:%M:%S%z', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S',
                    '%Y-%m-%d', '%Y%m%d'):
        try:
            stamp = datetime.strptime(text, pattern)
        except ValueError:
            continue
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(timezone.utc)
    return None


def _vtt_segments(path):
    rows = []
    stamp = None
    for line in Path(path).read_text(encoding='utf-8', errors='replace').splitlines():
        text = line.strip()
        if '-->' in text:
            start = text.split('-->')[0].strip().split(' ')[0].replace(',', '.')
            try:
                stamp = float(start.split(':')[0]) * 3600 + float(start.split(':')[1]) * 60 \
                    + float(start.split(':')[2])
            except (ValueError, IndexError):
                stamp = None
        elif text and stamp is not None and not text.startswith(('WEBVTT', 'Kind:', 'Language:')) \
                and not text.isdigit():
            rows.append({'start': round(stamp, 2), 'text': text})
            stamp = None
    return rows


def transcript(media, seconds, subs=None):
    """Platform captions first, local ASR as the fallback, absence recorded.

    A missing transcript never blocks the review: the visual proxy is the primary
    pass and the audio is there to listen to.
    """
    for path in subs or []:
        if Path(path).is_file():
            rows = _vtt_segments(path)
            if rows:
                return {'source': 'platform_captions', 'segments': rows}
    if seconds and seconds > ASR_MAX_SECONDS:
        return {'source': 'unavailable',
                'segments': [],
                'reason': f'{seconds / 3600:.1f} h source; ASR is bounded to '
                          f'{ASR_MAX_SECONDS / 60:.0f} min and no captions were shipped'}
    if not media:
        return {'source': 'unavailable', 'segments': [], 'reason': 'no audio track'}
    import speech_evidence
    rows = []
    limit = int(seconds or ASR_CHUNK_SECONDS)
    for offset in range(0, max(1, limit), ASR_CHUNK_SECONDS):
        try:
            # `transcribe` returns source-absolute times, so a later chunk is not
            # mistaken for a repeat of the opening.
            chunk = speech_evidence.transcribe(media, seconds=min(ASR_CHUNK_SECONDS,
                                                                 limit - offset),
                                               start=offset)
        except Exception as exc:                       # ASR is fallback, never a gate
            return {'source': 'unavailable', 'segments': rows, 'reason': str(exc)[:300]}
        rows.extend({'start': round(row['start'], 2), 'text': row['text']}
                    for row in chunk)
    return {'source': 'asr', 'segments': rows}


def _fetch(url, folder, seconds, subs):
    """Download the review copy: low resolution, whole, no production format.

    Captions are fetched separately and best-effort. They are an accelerator: a
    rate-limited caption endpoint must never cost us the whole review copy.
    """
    import os
    from media_tools import options
    import yt_dlp

    height = PROXY_SMALL_HEIGHT if (seconds or 0) <= LONG_SOURCE_SECONDS else PROXY_HEIGHT
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    os.environ['PATH'] = str(ROOT / 'runtime-bin') + os.pathsep + os.environ.get('PATH', '')
    settings = {**options(),
                'format': (f'bestvideo[height<={height}][ext=mp4]+bestaudio[ext=m4a]/'
                           f'best[height<={height}]'),
                'merge_output_format': 'mp4',
                'outtmpl': str(folder / 'review-copy.%(ext)s'),
                'max_filesize': MAX_PROXY_BYTES,
                'overwrites': True,
                'concurrent_fragment_downloads': 4}
    with yt_dlp.YoutubeDL(settings) as loader:
        info = loader.extract_info(url, download=True)
        media = Path(loader.prepare_filename(info))
    if not media.is_file():
        raise RuntimeError('No review copy was produced for ' + url)
    try:
        _captions(url, folder, subs)
    except Exception as exc:                 # labels are optional, never a gate
        print('  captions unavailable:', str(exc)[:200])
    return media, height


def _captions(url, folder, subs):
    """Best-effort platform captions; a 429 here is recorded, not fatal."""
    from media_tools import options
    import yt_dlp

    settings = {**options(),
                'skip_download': True,
                'writesubtitles': True,
                'writeautomaticsub': True,
                'subtitleslangs': ['en', 'en-orig', 'en-US'],
                'subtitlesformat': 'vtt/best',
                'outtmpl': str(Path(folder) / 'review-copy.%(ext)s')}
    with yt_dlp.YoutubeDL(settings) as loader:
        loader.extract_info(url, download=True)
    for candidate in Path(folder).glob('review-copy*.vtt'):
        subs.append(str(candidate))


def one(url, platform=None, local=None, folder=None, asr=True):
    """Build the review copy for one source and write its receipt."""
    import media_tools

    out = Path(folder) if folder else SCANS / key(url)
    out.mkdir(parents=True, exist_ok=True)
    receipt_path = out / 'scan.json'
    prior = _read(receipt_path)
    if prior.get('state') == 'ready' and Path(prior.get('proxy') or '').is_file():
        return prior

    info = {}
    error = None
    try:
        info = media_tools.metadata(url) if not local else {}
    except Exception as exc:
        error = str(exc)[:300]
    seconds = float((info or {}).get('duration') or 0)
    subs = []
    if local:
        media = Path(local)
        height = None
    else:
        media, height = _fetch(url, out, seconds, subs)

    proxy = proxy_video(media, out / 'review-5fps.mp4')
    audio = audio_track(media, out / 'review-audio.m4a')
    delta = delta_track(out / 'review-5fps.mp4')
    frames = len(delta) + 1
    duration = round(frames / REVIEW_FPS, 2)
    text = (transcript(str(out / 'review-audio.m4a'), seconds, subs)
            if asr else {'source': 'skipped', 'segments': []})
    _write(out / 'transcript.json', text)

    receipt = {
        'version': 1,
        'url': url,
        'platform': platform or (info or {}).get('extractor_key') or '',
        'state': 'ready',
        'created_at': _now(),
        'title': (info or {}).get('title') or '',
        'published_at': _iso_timestamp((info or {}).get('timestamp')
                                       or (info or {}).get('release_timestamp')),
        'duration': duration,
        'metadata_error': error,
        'review': {
            'fps': REVIEW_FPS,
            'frames': frames,
            'reviewed_seconds': duration,
            'coverage': 1.0,
            'height': height,
            'proxy': proxy,
            'audio': audio,
            'transcript': str(out / 'transcript.json'),
            'transcript_source': text.get('source'),
            'hints': hints(delta),
        },
    }
    _write(out / 'delta.json', {'fps': REVIEW_FPS, 'change': delta})
    _write(receipt_path, receipt)
    return receipt


def _iso_timestamp(value):
    if not value:
        return None
    try:
        return datetime.fromtimestamp(float(value), timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return None


# --------------------------------------------------------------------------
# The review queue: one video per source type, next one only when one fails.
# --------------------------------------------------------------------------

def findings():
    import discovery
    return discovery.distinct()


def _published(row):
    for field in DATE_FIELDS:
        stamp = _parse_date(row.get(field))
        if stamp is not None:
            return stamp
    return None


def _settings():
    return _read(ROOT / 'top5' / 'settings.json')


def build(at=None, low=None, high=None, grace=None):
    """Fresh findings grouped by method, newest first. Nothing is downloaded.

    Freshness is judged where the finding was first seen: a lead that was 3–24 h
    old when `discovery.record` wrote it stays reviewable, and only the bounded
    review grace can expire it. Bucketing by build time was the bug that threw
    away leads which were genuinely fresh when found.
    """
    at = at or datetime.now(timezone.utc)
    config = _settings()
    low = float(config.get('min_age_hours', 3) if low is None else low)
    high = float(config.get('max_age_hours', 24) if high is None else high)
    grace = float(config.get('review_grace_hours', 48) if grace is None else grace)
    fresh, aged, undated = {}, {}, {}
    for row in findings():
        method = f"{row.get('platform')}/{row.get('method')}"
        if method not in REVIEW_METHODS:
            continue
        published = _published(row)
        anchor = _parse_date(row.get('at'))
        if published is None or anchor is None:
            undated.setdefault(method, []).append({
                'url': row.get('url'), 'at': row.get('at'), 'published_at': None,
                'found_age_hours': None, 'waited_hours': None,
                'title': row.get('title') or row.get('note') or ''})
            continue
        found_age = (anchor - published).total_seconds() / 3600
        waited = (at - anchor).total_seconds() / 3600
        item = {'url': row.get('url'), 'at': row.get('at'),
                'published_at': published.isoformat(),
                'found_age_hours': round(found_age, 1),
                'waited_hours': round(waited, 1),
                'title': row.get('title') or row.get('note') or ''}
        inside = low <= found_age <= high and 0 <= waited <= grace
        (fresh if inside else aged).setdefault(method, []).append(item)
    for bucket in (fresh, aged, undated):
        for rows in bucket.values():
            rows.sort(key=lambda item: item.get('published_at') or '', reverse=True)
    state = _read(QUEUE)
    if not state.get('methods'):
        state = {'version': 1, 'built_at': _now(), 'methods': state.get('methods') or {}}
    # The queue keeps verdicts across rebuilds: a refusal is evidence, not noise.
    state['fresh'] = fresh
    state['undated_rows'] = undated
    state['aged'] = {name: len(rows) for name, rows in aged.items()}
    state['undated'] = {name: len(rows) for name, rows in undated.items()}
    state['window'] = {'min_age_hours': low, 'max_age_hours': high,
                       'review_grace_hours': grace}
    state['built_at'] = _now()
    _write(QUEUE, state)
    return state


def take(method=None, state=None):
    """The next untried fresh lead for one method (or the first method that has one).

    Undated methods (Twitch clips carry a slug and an offset, not a creation
    time) are still reviewable: their real date is resolved from the media
    metadata during the scan, and refusing them here would silently drop a whole
    platform from the queue.
    """
    state = state or build()
    order = [method] if method else list(state.get('fresh') or {})
    for name in order:
        tried = set((state.get('methods') or {}).get(name, {}).get('tried') or [])
        for row in (state.get('fresh') or {}).get(name) or []:
            if row['url'] not in tried:
                return {'method': name, 'platform': REVIEW_METHODS[name], **row}
    if method:
        tried = set((state.get('methods') or {}).get(method, {}).get('tried') or [])
        for row in (state.get('undated_rows') or {}).get(method) or []:
            if row['url'] not in tried:
                return {'method': method, 'platform': REVIEW_METHODS[method],
                        'date': 'resolved at scan', **row}
    return None


def advance(method, url, outcome, note='', state=None):
    """Record what reviewing one video produced, so the queue never loops."""
    if outcome not in ('found', 'nothing', 'blocked'):
        raise ValueError('outcome must be found, nothing or blocked')
    state = state or _read(QUEUE) or build()
    methods = state.setdefault('methods', {})
    row = methods.setdefault(method, {'tried': [], 'verdicts': {}})
    if url not in row['tried']:
        row['tried'].append(url)
    row['verdicts'][url] = {'outcome': outcome, 'note': str(note or '')[:500],
                            'at': _now()}
    row['cursor'] = len(row['tried'])
    state['updated_at'] = _now()
    _write(QUEUE, state)
    remaining = [item['url'] for item in (state.get('fresh') or {}).get(method, [])
                 if item['url'] not in set(row['tried'])]
    return {'method': method, 'outcome': outcome, 'tried': len(row['tried']),
            'remaining': len(remaining)}


def status(state=None):
    state = state or _read(QUEUE)
    rows = []
    for method in sorted(REVIEW_METHODS):
        fresh = (state.get('fresh') or {}).get(method) or []
        tried = (state.get('methods') or {}).get(method, {}).get('tried') or []
        rows.append({'method': method, 'fresh': len(fresh), 'tried': len(tried),
                     'remaining': len([r for r in fresh if r['url'] not in set(tried)]),
                     'aged': (state.get('aged') or {}).get(method, 0),
                     'undated': (state.get('undated') or {}).get(method, 0)})
    return {'built_at': state.get('built_at'), 'review_fps': REVIEW_FPS,
            'methods': rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    item = sub.add_parser('one')
    item.add_argument('url')
    item.add_argument('--platform')
    item.add_argument('--local')
    item.add_argument('--folder')
    item.add_argument('--no-asr', action='store_true')

    sub.add_parser('queue')
    take_parser = sub.add_parser('take')
    take_parser.add_argument('--method')
    done = sub.add_parser('advance')
    done.add_argument('--method', required=True)
    done.add_argument('--url', required=True)
    done.add_argument('--outcome', required=True,
                      choices=['found', 'nothing', 'blocked'])
    done.add_argument('--note', default='')
    sub.add_parser('status')

    args = parser.parse_args()
    if args.command == 'one':
        print(json.dumps(one(args.url, args.platform, args.local, args.folder,
                             asr=not args.no_asr), indent=2, ensure_ascii=False))
    elif args.command == 'queue':
        print(json.dumps(build(), indent=2)[:4000])
    elif args.command == 'take':
        print(json.dumps(take(args.method), indent=2, ensure_ascii=False))
    elif args.command == 'advance':
        print(json.dumps(advance(args.method, args.url, args.outcome, args.note),
                         indent=2))
    else:
        print(json.dumps(status(), indent=2))


if __name__ == '__main__':
    main()
