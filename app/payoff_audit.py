"""Machine-check the narrated payoff against the frames that will render.

The lifecycle used to trust a hand-authored ``payoff_window``. Three clips then
shipped with the window on the drive-up, a cut that ended before the flip, and a
cover crop that excluded the subject. The manifest was plausible; the export was
not. This module is the missing contract:

* the payoff window must contain the strongest motion in the edited clip;
* the clip must continue after the window so a consequence can land;
* the cover crop the renderer will use must contain the peak action;
* every concrete consequence named in the narration must appear in the recorded
  ``payoff_observation`` (written from payoff frames, not from the setup).

It reads decoded frames and recorded text only. It does not pretend to understand
the scene; it refuses to certify a window the pixels and the observation do not
support.
"""
from __future__ import annotations

import re

import framing

# A peak just outside the authored window is usually a sampling edge; anything
# beyond this is a window centred on the wrong part of the event.
PEAK_TOLERANCE = 0.75
# The window's strongest sample must be a real share of the clip's peak, so a
# window that only catches the tail of the action is not certified.
WINDOW_PEAK_SHARE = 0.45
# Eight frames per second is denser than the 6 fps framing sampler, because this
# gate decides whether an action is inside the window at all.
AUDIT_FPS = 8
MIN_TAIL_SECONDS = 0.8
CROP_MARGIN = 0.02
MIN_OBSERVATION_WORDS = 5

# Consequence claims the narrator can make about the payoff. A claim is only
# accepted when the payoff observation contains its evidence vocabulary. Setup
# words ("he robbed the car") are deliberately absent: this gate is about the
# thing the viewer is promised and must see.
_CLAIMS = (
    (r'\b(?:under|beneath)\s+(?:a\s+|the\s+)?truck\b', ('truck',), 'under a truck'),
    (r'\b(?:on|onto|against)\s+(?:its|the)\s+nose\b',
     ('nose', 'vertical', 'upright', 'stood'), 'on its nose'),
    (r'\b(?:on|onto)\s+(?:its|the)\s+roof\b',
     ('roof', 'upside down', 'inverted'), 'on its roof'),
    (r'\b(?:threw|throws|thrown|fling|flings|flung|hurl|hurls|hurled)\b',
     ('throw', 'threw', 'thrown', 'fling', 'flung', 'hurl', 'hurled', 'launch',
      'slam', 'toss'), 'a throw'),
    (r'\b(?:exploded|explodes|explosion|blew\s+up|blown\s+up)\b',
     ('explod', 'fire', 'blast', 'blew', 'burn'), 'an explosion'),
    (r'\b(?:dragged|drags|dragging)\b',
     ('drag', 'dragged', 'under', 'pulled'), 'dragging'),
    (r'\b(?:wedged|wedges|wedging)\b',
     ('wedge', 'stuck', 'jammed', 'trapped'), 'wedged'),
    (r'\b(?:flipped|flips|flipping)\b',
     ('flip', 'flipped', 'roll', 'rolled', 'tumble', 'tumbled', 'spun', 'roof'),
     'a flip'),
)


def cuts_of(moment):
    """Edited-cut list, accepting the older single start/end form."""
    cuts = moment.get('cuts') or [[moment.get('start', 0), moment.get('end', 0)]]
    return [(float(a), float(b)) for a, b in cuts]


def edited_length(moment):
    return sum(b - a for a, b in cuts_of(moment))


def _crop_region(moment):
    crop = moment.get('crop')
    return crop if crop and len(crop) == 4 else None


def motion_profile(moment, source, fps=AUDIT_FPS):
    """Motion rows with times relative to the edited clip, not the source.

    Coordinates are remapped into the optional source crop so they describe the
    picture the renderer actually scales.
    """
    face = moment.get('face_crop') or source.get('face_crop')
    region = _crop_region(moment)
    rows, cursor = [], 0.0
    for a, b in cuts_of(moment):
        chunk = framing.motion_rows(source['file'], a, b - a, source['width'],
                                    source['height'], face=face, region=region,
                                    fps=fps)
        for row in chunk:
            row = dict(row)
            if region:
                x, _, width, _ = region
                for key in ('x', 'lo', 'hi'):
                    if row.get(key) is not None:
                        row[key] = (row[key] * source['width'] - x) / width
            row['t'] = round(cursor + row['t'], 3)
            rows.append(row)
        cursor += b - a
    return rows


def focus_window(focus, source_width, source_height, box_width, box_height):
    """Visible source-width fractions for a CSS object-position percentage."""
    crop_width = framing.cover_width(source_width, source_height, box_width, box_height)
    spare = source_width - crop_width
    if spare <= 1:
        return 0.0, 1.0
    offset = min(max(float(focus) / 100.0 * spare, 0.0), spare)
    return offset / source_width, (offset + crop_width) / source_width


def expected_focus(moment, source, rows, single=False):
    """The focus the renderer will use, reproduced from the same measurement.

    Composition calls ``framing.place`` on the payoff window at the framing
    sampler's 6 fps. Auditing a median from the 8 fps peak sampler produced a
    different focus (up to 6 points on this episode), so the crop the audit
    certified was not always the crop the renderer used. Reproduce the
    renderer's own call here; keep the 8 fps rows for locating the peak.
    """
    if moment.get('focus_override') is not None:
        return float(moment['focus_override']), 'override'
    if moment.get('auto_center') is False or moment.get('framing') == 'contain':
        return float(moment.get('focus', 50)), 'manifest'
    a, b = moment['payoff_window']
    layout = moment.get('layout') or ('split' if (moment.get('face_crop') or source.get('face_crop')) else 'full')
    box = (1080, 960) if layout == 'split' else ((1080, 1620) if single else (1080, 1920))
    face = moment.get('face_crop') or source.get('face_crop')
    cuts = cuts_of(moment)
    if len(cuts) == 1:
        placed = framing.place(source['file'], cuts[0][0] + a, b - a,
                               source['width'], source['height'], *box, face=face)
        if placed:
            return float(placed['focus']), 'auto'
    else:
        # A joined multi-cut asset runs from 0; sample the cuts at the
        # renderer's rate so the median describes the same joined timeline.
        focus_rows = motion_profile(moment, source, fps=framing.SAMPLE_FPS)
        centres = [row['x'] for row in focus_rows
                   if a <= row['t'] <= b and row.get('x') is not None]
        if len(centres) >= 3:
            import numpy as np
            return framing.focus_percent(float(np.median(centres)) * source['width'],
                                         source['width'], source['height'], *box), 'auto'
    return float(moment.get('focus', 50)), 'manifest'


def _check_claim(moment):
    """Reject a consequence the payoff observation does not actually name."""
    observation = str(moment.get('payoff_observation') or '')
    words = observation.split()
    if len(words) < MIN_OBSERVATION_WORDS:
        raise ValueError(
            'Record payoff_observation: what is visible INSIDE the payoff window '
            '(at least {} words): '.format(MIN_OBSERVATION_WORDS) + str(moment.get('name')))
    low = observation.lower()
    narration = str(moment.get('narration') or '')
    for pattern, evidence, label in _CLAIMS:
        if re.search(pattern, narration, re.I) and not any(word in low for word in evidence):
            raise ValueError(
                f'Narration claims {label} but payoff_observation does not show it: '
                f'{moment.get("name")}. Rewrite the line or move the payoff to frames that prove it.')


def audit_moment(moment, source, single=False):
    """Return a recorded report, or raise with the exact unsupported claim."""
    a, b = moment.get('payoff_window', [-1, -1])
    length = edited_length(moment)
    if not 0 <= a < b <= length:
        raise ValueError('Define the actual payoff_window relative to edited clip')
    if length - b < MIN_TAIL_SECONDS:
        raise ValueError(
            f'Clip ends {length - b:.2f}s after the payoff; leave at least '
            f'{MIN_TAIL_SECONDS:.1f}s for the consequence to land: {moment.get("name")}')
    _check_claim(moment)
    rows = motion_profile(moment, source)
    located = [row for row in rows if row.get('x') is not None]
    if len(located) < 2:
        raise ValueError(
            'Payoff audit could not measure moving action in this clip; '
            'choose a legible event or inspect the source again: ' + str(moment.get('name')))
    peak = max(located, key=lambda row: row['energy'])
    if not a - PEAK_TOLERANCE <= peak['t'] <= b + PEAK_TOLERANCE:
        raise ValueError(
            f'Payoff window {a:.2f}–{b:.2f}s misses the strongest action at '
            f'{peak["t"]:.2f}s: {moment.get("name")}. Move the window onto the action and re-cut.')
    window = [row for row in located if a - 1e-9 <= row['t'] <= b + 1e-9]
    if len(window) < 2:
        raise ValueError(f'Payoff window shows no measurable action: {moment.get("name")}')
    window_peak = max(row['energy'] for row in window)
    if window_peak < peak['energy'] * WINDOW_PEAK_SHARE:
        raise ValueError(
            f'Payoff window catches only {window_peak / peak["energy"]:.0%} of the '
            f'strongest action: {moment.get("name")}. Extend the window over the actual payoff.')

    report = {'rank': moment.get('rank'), 'clip_seconds': round(length, 3),
              'payoff_window': [round(a, 3), round(b, 3)],
              'peak_seconds': round(peak['t'], 3),
              'peak_energy': round(peak['energy'], 3),
              'window_peak_energy': round(window_peak, 3), 'crop': 'contain',
              'focus': None}
    if moment.get('framing') == 'contain':
        return report

    layout = moment.get('layout') or ('split' if (moment.get('face_crop') or source.get('face_crop')) else 'full')
    box = (1080, 960) if layout == 'split' else ((1080, 1620) if single else (1080, 1920))
    focus, source_of_focus = expected_focus({**moment, 'layout': layout}, source, rows, single=single)
    if source_of_focus == 'override' and not moment.get('focus_override_reason'):
        raise ValueError('Record why this focus_override is needed: ' + str(moment.get('name')))
    low, high = focus_window(focus, source['width'], source['height'], *box)
    if not low + CROP_MARGIN <= peak['x'] <= high - CROP_MARGIN:
        raise ValueError(
            f'Cover crop excludes the strongest action: peak at {peak["x"]:.0%} of the frame, '
            f'crop shows {low:.0%}–{high:.0%}. Set a verified focus_override or use contain: '
            + str(moment.get('name')))
    report.update(crop='cover', focus=round(float(focus), 1), focus_source=source_of_focus,
                  visible=[round(low, 3), round(high, 3)])
    return report
