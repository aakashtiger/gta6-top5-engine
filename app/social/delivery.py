"""Derived delivery copies of a reviewed export for Instagram's upload limit.

Meta's resumable upload endpoint accepts a local file only while its ingest
work fits a fixed budget. A 1080x1920 master longer than about a minute fails
with ProcessingFailedError / FILE_NOT_FOUND even when the file is small: the
bytes are never stored, so retries and chunking cannot help. Downscaling the
same edit to 720x1280 with a capped bitrate keeps the upload inside the budget
and leaves the master, its review hashes and the YouTube upload untouched.

The variant is a transport decision, never a content edit: same frames, same
audio, same duration. It is hashed and recorded next to the master hash so a
receipt shows exactly which bytes each platform received.
"""
import hashlib
import json
import re
import subprocess
from pathlib import Path

import imageio_ffmpeg

VARIANT_WIDTH = 720
VARIANT_HEIGHT = 1280
VARIANT_VIDEO_BPS = 1_800_000
VARIANT_AUDIO_BPS = 96_000
MASTER_SECONDS = 45.0
MASTER_WIDTH = 1080
MASTER_HEIGHT = 1920


def digest(path):
    sha = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            sha.update(block)
    return sha.hexdigest()


def probe(path):
    """Read duration and frame size without ffprobe, which is not installed."""
    result = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-hide_banner', '-i', str(path)],
                            capture_output=True, text=True, encoding='utf-8', errors='replace')
    text = result.stderr or ''
    seconds = 0.0
    width = height = 0
    for line in text.splitlines():
        if 'Duration:' in line and seconds == 0.0:
            stamp = line.split('Duration:')[1].split(',')[0].strip()
            hours, minutes, tail = stamp.split(':')
            seconds = int(hours) * 3600 + int(minutes) * 60 + float(tail)
        if 'Video:' in line and not width:
            match = re.search(r'(\d{2,5})x(\d{2,5})', line)
            if match:
                width, height = int(match.group(1)), int(match.group(2))
    if not seconds or not width or not height:
        raise ValueError('Could not read duration and frame size from ' + str(path))
    return {'seconds': round(seconds, 3), 'width': width, 'height': height,
            'bytes': Path(path).stat().st_size}


def needs_variant(info):
    """True when the master is too heavy for one resumable ingest request."""
    if info['seconds'] > MASTER_SECONDS:
        return True
    return info['width'] > MASTER_WIDTH or info['height'] > MASTER_HEIGHT


def reason(info):
    if info['seconds'] > MASTER_SECONDS:
        return (f"{info['seconds']:.1f}s at {info['width']}x{info['height']} exceeds the "
                f'{MASTER_SECONDS:.0f}s single-request ingest budget; downscaled to '
                f'{VARIANT_WIDTH}x{VARIANT_HEIGHT} at {VARIANT_VIDEO_BPS // 1000} kbps')
    return (f"{info['width']}x{info['height']} exceeds the {MASTER_WIDTH}x{MASTER_HEIGHT} "
            'single-request ingest budget')


def instagram_source(export, project):
    """Return (file, record) where file is what Instagram should ingest.

    The master export is used unchanged when it is short enough. Otherwise a
    cached 720x1280 copy is derived, verified against the master hash, and
    described in instagram-source.json for the publication receipt.
    """
    export = Path(export)
    project = Path(project)
    info = probe(export)
    master_sha = digest(export)
    if not needs_variant(info):
        return export, {'variant': False, 'master': info, 'master_sha256': master_sha,
                        'upload_sha256': master_sha}

    manifest = project / 'instagram-source.json'
    variant = project / 'instagram-source.mp4'
    if manifest.is_file() and variant.is_file():
        recorded = json.loads(manifest.read_text(encoding='utf-8-sig'))
        if (recorded.get('master_sha256') == master_sha
                and recorded.get('variant_sha256') == digest(variant)):
            return variant, recorded

    command = [imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-v', 'error', '-i', str(export),
               '-vf', f'scale={VARIANT_WIDTH}:{VARIANT_HEIGHT}:flags=lanczos',
               '-c:v', 'libx264', '-preset', 'medium',
               '-b:v', str(VARIANT_VIDEO_BPS), '-maxrate', str(VARIANT_VIDEO_BPS),
               '-bufsize', str(VARIANT_VIDEO_BPS * 2),
               '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', str(VARIANT_AUDIO_BPS),
               '-movflags', '+faststart', str(variant)]
    subprocess.run(command, check=True)
    derived = probe(variant)
    if abs(derived['seconds'] - info['seconds']) > 1.5:
        raise ValueError('Instagram delivery copy changed duration: '
                         f"{info['seconds']:.2f}s -> {derived['seconds']:.2f}s")
    record = {'variant': True, 'master': info, 'master_sha256': master_sha,
              'variant_sha256': digest(variant), 'variant_info': derived,
              'reason': reason(info),
              'settings': {'width': VARIANT_WIDTH, 'height': VARIANT_HEIGHT,
                           'video_bps': VARIANT_VIDEO_BPS, 'audio_bps': VARIANT_AUDIO_BPS}}
    manifest.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
    return variant, record
