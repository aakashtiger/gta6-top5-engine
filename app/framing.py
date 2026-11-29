"""Centre the payoff inside the vertical cover crop.

A 16:9 capture cut into 9:16 shows only about a third of its width. The old cuts
kept a fixed 50% crop, so the gunfight, the NPC and the crash often sat at the
edge. This measures where the picture actually moves during the payoff and turns
that into the `object-position` percentage the renderer needs.

The analysis is deliberately simple: decode a few frames per second at low
resolution, difference consecutive frames, ignore the outer border and the
streamer facecam rectangle, and take the median centre of the strongest motion.
It is a framing aid, not a claim about what the action means.
"""
import subprocess

import numpy as np
import imageio_ffmpeg

MIN_ENERGY = 0.3  # mean 0-255 difference between sampled frames
SAMPLE_FPS = 6
SAMPLE_WIDTH = 320
# Weighted column percentiles describe the compact support of the strongest
# motion. The 10–90 band ignores stray flicker at the extreme edges.
LOW_FRACTION = 0.10
HIGH_FRACTION = 0.90


def cover_width(source_width, source_height, box_width, box_height):
    """Width in source pixels of the rectangle left by a cover crop."""
    aspect = box_width / box_height
    if source_width / source_height > aspect:
        return float(source_height) * aspect
    return float(source_width)


def focus_percent(center_x, source_width, source_height, box_width, box_height):
    """Map an action centre in source pixels to CSS object-position."""
    crop_w = cover_width(source_width, source_height, box_width, box_height)
    spare = source_width - crop_w
    if spare <= 1:
        return 50.0
    offset = min(max(center_x - crop_w / 2, 0.0), spare)
    return round(offset / spare * 100, 1)


def _frames(path, start, seconds, source_width, source_height, fps=SAMPLE_FPS):
    height = int(round(SAMPLE_WIDTH * source_height / source_width))
    height += height % 2
    height = max(2, height)
    raw = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-ss', f'{max(0.0, start):.3f}',
         '-t', f'{max(0.05, seconds):.3f}', '-i', str(path), '-vf',
         f'fps={fps},scale={SAMPLE_WIDTH}:{height},format=gray', '-f', 'rawvideo', '-'],
        capture_output=True, check=True).stdout
    size = SAMPLE_WIDTH * height
    count = len(raw) // size
    if count < 2:
        return np.empty((0, height, SAMPLE_WIDTH), dtype=np.float32)
    return np.frombuffer(raw[:count * size], dtype=np.uint8).reshape(
        count, height, SAMPLE_WIDTH).astype(np.float32)


def _mask(height, width, source_width, source_height, face=None, region=None):
    """Ignored pixels: outer border, the facecam, and anything outside `region`."""
    mask = np.ones((height, width), dtype=np.float32)
    border_y, border_x = max(1, height // 32), max(1, width // 32)
    mask[:border_y] = 0
    mask[-border_y:] = 0
    mask[:, :border_x] = 0
    mask[:, -border_x:] = 0
    if face and len(face) == 4:
        x, y, w, h = face
        x0 = int(min(width, max(0, round(x / source_width * width))))
        x1 = int(min(width, max(0, round((x + w) / source_width * width))))
        y0 = int(min(height, max(0, round(y / source_height * height))))
        y1 = int(min(height, max(0, round((y + h) / source_height * height))))
        mask[y0:y1, x0:x1] = 0
    if region and len(region) == 4:
        x, y, w, h = region
        x0 = int(min(width, max(0, round(x / source_width * width))))
        x1 = int(min(width, max(0, round((x + w) / source_width * width))))
        y0 = int(min(height, max(0, round(y / source_height * height))))
        y1 = int(min(height, max(0, round((y + h) / source_height * height))))
        keep = np.zeros((height, width), dtype=np.float32)
        keep[max(0, y0):min(height, y1), max(0, x0):min(width, x1)] = 1
        mask *= keep
    return mask


def motion_rows(path, start, seconds, source_width, source_height, face=None,
                region=None, fps=SAMPLE_FPS):
    """Per-sample motion energy and horizontal support, in sampled-frame time.

    Each row is `{t, energy, x, lo, hi}`. `x` is the weighted centre and `lo`/`hi`
    the weighted 10th/90th percentile of the strongest difference pixels, all as
    fractions of the source width. Rows below `MIN_ENERGY` carry no centre.
    """
    frames = _frames(path, start, seconds, source_width, source_height, fps=fps)
    if len(frames) < 2:
        return []
    height, width = frames.shape[1:]
    dv = np.abs(np.diff(frames, axis=0))
    mask = _mask(height, width, source_width, source_height, face=face, region=region)
    xs = np.arange(width, dtype=np.float32)
    rows = []
    for index, diff in enumerate(dv):
        energy = float(diff.mean())
        row = {'t': (index + 1) / fps, 'energy': energy, 'x': None, 'lo': None, 'hi': None}
        if energy >= MIN_ENERGY:
            values = diff[mask > 0]
            if values.size:
                threshold = np.percentile(values, 85)
                weights = np.where(diff >= max(threshold, 4.0), diff, 0) * mask
                total = float(weights.sum())
                if total > 1e-6:
                    columns = weights.sum(axis=0)
                    cdf = np.cumsum(columns) / total
                    row.update(
                        x=float((columns * xs).sum() / total / width),
                        lo=float(np.searchsorted(cdf, LOW_FRACTION) / width),
                        hi=float(np.searchsorted(cdf, HIGH_FRACTION) / width))
        rows.append(row)
    return rows


def action_center(path, start, seconds, source_width, source_height, face=None):
    """Median horizontal centre of the strongest motion in the window.

    `face` is the facecam rectangle in source pixels; its motion belongs to the
    streamer's reaction, not to the gameplay being centred.
    """
    rows = motion_rows(path, start, seconds, source_width, source_height, face=face)
    if len(rows) < 2:
        return None
    centres = [row['x'] for row in rows if row['x'] is not None]
    energies = [row['energy'] for row in rows]
    if len(centres) < 3:
        return None
    return {'x': float(np.median(centres)), 'energy': float(np.median(energies)),
            'samples': len(centres)}


def place(path, start, seconds, source_width, source_height, box_width, box_height,
          face=None):
    """Return the focus percentage for one payoff window, or None when unclear."""
    found = action_center(path, start, seconds, source_width, source_height, face=face)
    if not found:
        return None
    return {'focus': focus_percent(found['x'] * source_width, source_width, source_height,
                                   box_width, box_height),
            'observed': found}
