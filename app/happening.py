"""Hard gate for a visible, dramatic happening inside a gaming clip.

The old payoff audit answered "is there motion inside the window?". Smoke, a
camera pan, a HUD animation and a red damage flash all answered yes. That is why
a car nudging a kerb, a dark wide shot and a death screen could pass as "crazy".

This module answers a different question: *does a named subject visibly change
state, with the change centred, legible and followed by a consequence?* It
requires the manifest to declare the event instead of describing it in prose:

    "happening": {
      "type": "throw",
      "onset": 2.2,
      "action": 3.0,
      "consequence": 4.5,
      "before": "the giant stands over the player",
      "after": "the player is airborne and lands in the dirt",
      "observation": "The giant grabs the player by the head and throws him."
    }

Times are seconds relative to the EDITED clip (after cuts), the same timeline as
``payoff_window``. The gate then measures the decoded frames:

* the dramatic action type is allowed for the format (a wedge/drive/park is not);
* the action happens inside the payoff window and is the strongest local motion;
* the action is legible (contrast, not mostly black) in any light, including night;
* the action is a bounded area, not the whole frame moving;
* the consequence is legible, later, and the motion settles after the peak;
* the before/after frames are structurally different, so the state really changed;
* the action centre stays inside the crop the renderer will use.

Fail closed. A clip with no declared happening, or with a happening the frames
do not support, raises and the episode stays unfinished.
"""
from __future__ import annotations

import re

import numpy as np

import framing

VERSION = 1

# A "happening" must be a dramatic change, not ordinary motion. The format
# contract can narrow this list; it cannot silently widen it with prose.
DRAMATIC_TYPES = (
    'throw', 'flip', 'ejection', 'launch', 'crash', 'impact', 'explosion',
    'collapse', 'drag', 'tumble', 'ragdoll', 'crush', 'smash', 'rollover',
)
# These are explicitly not enough for a crazy-moments countdown.
LOW_VALUE_TYPES = ('wedge', 'drive', 'park', 'smoke', 'bump', 'idle', 'walk', 'drift')

DEFAULT_RULES = {
    'required': True,
    'allowed_types': list(DRAMATIC_TYPES),
    'banned_types': list(LOW_VALUE_TYPES),
    'min_action_seconds': 0.20,
    'max_action_seconds': 5.0,
    'min_tail_seconds': 0.35,
    'min_contrast': 38.0,
    'max_dark_fraction': 0.72,
    'min_bright_fraction': 0.0,
    'min_state_change': 4.0,
    'min_active_fraction': 0.012,
    'max_active_fraction': 0.72,
    'min_action_share': 0.30,
    'settle_ratio': 0.78,
    'settle_window_seconds': 1.20,
    'sample_fps': 8,
}

MIN_WORDS = 4
ACTION_TOLERANCE = 0.35
# A user-approved night scene still has to show *something*; this is a floor
# against a black frame or a death screen, not a lighting standard.
MIN_DARK_SCENE_LUMINANCE = 6.0


def dark_scene_permission(moment):
    """The recorded user decision that a genuinely dark scene may stay.

    GTA 6 has real night interiors, and the default legibility floor is a
    daylight standard. A moment may carry `dark_scene` with the user's own
    instruction; the gate then keeps every motion, state-change and crop rule
    and records the exception instead of silently lowering the threshold.
    """
    value = moment.get('dark_scene') or {}
    if value.get('requested_by') == 'user' and str(value.get('instruction') or '').strip():
        return value
    return None


def cuts_of(moment):
    cuts = moment.get('cuts') or [[moment.get('start', 0), moment.get('end', 0)]]
    return [(float(a), float(b)) for a, b in cuts]


def edited_length(moment):
    return sum(b - a for a, b in cuts_of(moment))


def source_time(moment, edited_seconds):
    """Map an edited-clip time to the source file time."""
    cursor = 0.0
    for a, b in cuts_of(moment):
        length = b - a
        if edited_seconds <= cursor + length + 1e-9:
            return a + max(0.0, edited_seconds - cursor)
        cursor += length
    raise ValueError('Happening time is past the end of the edited clip')


def _read_frames(moment, source, fps):
    """Sampled grayscale frames on the edited timeline."""
    rows = []
    cursor = 0.0
    for a, b in cuts_of(moment):
        chunk = framing._frames(source['file'], a, b - a, source['width'],
                                source['height'], fps=fps)
        for index, frame in enumerate(chunk):
            rows.append((cursor + index / fps, frame))
        cursor += b - a
    return rows


def _mask(moment, source, height, width):
    face = moment.get('face_crop') or source.get('face_crop')
    region = moment.get('crop') if moment.get('crop') and len(moment['crop']) == 4 else None
    return framing._mask(height, width, source['width'], source['height'],
                         face=face, region=region)


def _grid(diff, mask, grid=(9, 16)):
    """Coarse block change, active area, and its weighted centre."""
    height, width = diff.shape
    rows, cols = grid
    block_h, block_w = height // rows, width // cols
    if block_h < 2 or block_w < 2:
        raise ValueError('Frame is too small to measure a happening')
    trimmed = diff[:rows * block_h, :cols * block_w]
    keep = mask[:rows * block_h, :cols * block_w]
    blocks = trimmed.reshape(rows, block_h, cols, block_w).mean(axis=(1, 3))
    weights = keep.reshape(rows, block_h, cols, block_w).mean(axis=(1, 3))
    valid = weights > 0.4
    values = blocks[valid]
    if not values.size:
        raise ValueError('No visible gameplay area to measure a happening')
    median = float(np.median(values))
    threshold = max(3.0, median * 1.8)
    active = (blocks >= threshold) & valid
    active_count = int(active.sum())
    fraction = active_count / max(1, int(valid.sum()))
    if active_count:
        ys, xs = np.nonzero(active)
        weight = blocks[active]
        centre = (
            float((xs * weight).sum() / weight.sum() / cols),
            float((ys * weight).sum() / weight.sum() / rows),
        )
    else:
        centre = (None, None)
    return {
        'coarse': float(values.mean()),
        'active_fraction': float(fraction),
        'centre': centre,
        'peak_block': float(values.max()),
    }


def _legibility(frame, mask):
    values = frame[mask > 0]
    if not values.size:
        raise ValueError('No visible gameplay pixels to judge legibility')
    luminance = float(values.mean())
    contrast = float(values.std())
    dark = float((values < 25).mean())
    bright = float((values > 140).mean())
    return {'luminance': luminance, 'contrast': contrast,
            'dark_fraction': dark, 'bright_fraction': bright}


def _samples(moment, source, fps):
    frames = _read_frames(moment, source, fps)
    if len(frames) < 3:
        raise ValueError('Could not decode enough frames for the happening audit')
    mask = _mask(moment, source, *frames[0][1].shape)
    samples = []
    for index in range(1, len(frames)):
        left_time, left = frames[index - 1]
        right_time, right = frames[index]
        diff = np.abs(right - left)
        metrics = _grid(diff, mask)
        metrics.update({
            'start': left_time,
            'end': right_time,
            'mid': (left_time + right_time) / 2,
            'left': left,
            'right': right,
            'mask': mask,
        })
        samples.append(metrics)
    return samples


def _nearest(samples, when):
    if not samples:
        raise ValueError('No decoded frames to audit')
    return min(samples, key=lambda row: abs(row['mid'] - when))


def _words(value):
    return len(re.findall(r"[A-Za-z0-9']+", str(value or '')))


def _check_declaration(moment, rules):
    happening = moment.get('happening')
    if not isinstance(happening, dict):
        raise ValueError(
            'Declare moment.happening {type, onset, action, consequence, before, '
            'after, observation}; a clip without a visible happening cannot be selected: '
            + str(moment.get('name')))
    kind = str(happening.get('type') or '').strip().lower()
    allowed = {str(x).lower() for x in rules.get('allowed_types') or DRAMATIC_TYPES}
    banned = {str(x).lower() for x in rules.get('banned_types') or LOW_VALUE_TYPES}
    if not kind:
        raise ValueError('Happening type is missing: ' + str(moment.get('name')))
    if kind in banned:
        raise ValueError(
            f'"{kind}" is not a crazy happening: it is ordinary motion with no dramatic '
            f'consequence. Find a clip where something changes visibly and lands: ' + str(moment.get('name')))
    if '*' not in allowed and 'any' not in allowed and kind not in allowed:
        raise ValueError(
            f'Happening type "{kind}" is not allowed by this format. Allowed: '
            + ', '.join(sorted(allowed)))
    try:
        onset = float(happening['onset'])
        action = float(happening['action'])
        consequence = float(happening['consequence'])
    except (KeyError, TypeError, ValueError):
        raise ValueError('Happening needs numeric onset, action and consequence times: '
                         + str(moment.get('name'))) from None
    length = edited_length(moment)
    if not (0 <= onset <= action <= consequence <= length):
        raise ValueError(
            f'Happening times must run onset <= action <= consequence inside the '
            f'{length:.2f}s cut: ' + str(moment.get('name')))
    if action - onset < 0.05:
        raise ValueError('Happening needs a visible onset before the action: '
                         + str(moment.get('name')))
    if consequence - action < 0.15:
        raise ValueError('Happening needs a visible consequence after the action: '
                         + str(moment.get('name')))
    window = [float(x) for x in (moment.get('payoff_window') or [-1, -1])]
    if not window[0] - ACTION_TOLERANCE <= action <= window[1] + ACTION_TOLERANCE:
        raise ValueError(
            f'The declared action at {action:.2f}s is outside the payoff window '
            f'{window[0]:.2f}–{window[1]:.2f}s; the renderer would show the wrong part: '
            + str(moment.get('name')))
    if length - consequence < float(rules.get('min_tail_seconds', 0.35)):
        raise ValueError(
            f'Only {length - consequence:.2f}s remains after the consequence; leave '
            f'at least {rules.get("min_tail_seconds", 0.35):.2f}s so it can land: '
            + str(moment.get('name')))
    for field in ('before', 'after', 'observation'):
        if _words(happening.get(field)) < MIN_WORDS:
            raise ValueError(
                f'Happening {field} must describe what is seen in at least '
                f'{MIN_WORDS} words: ' + str(moment.get('name')))
    if str(happening['before']).strip().lower() == str(happening['after']).strip().lower():
        raise ValueError('Happening before and after describe the same state: '
                         + str(moment.get('name')))
    observation = str(moment.get('payoff_observation') or '')
    if _words(observation) < 5:
        raise ValueError('Record payoff_observation for the happening: '
                         + str(moment.get('name')))
    return happening, onset, action, consequence, length


def _check_metrics(samples, happening, onset, action, consequence, moment, source, rules):
    action_row = _nearest(samples, action)
    permission = dark_scene_permission(moment)
    window = [float(x) for x in (moment.get('payoff_window') or [action, action])]
    in_window = [row for row in samples if window[0] - 1e-9 <= row['mid'] <= window[1] + 1e-9]
    if not in_window:
        raise ValueError('Payoff window has no measurable frames: ' + str(moment.get('name')))
    window_peak = max(row['coarse'] for row in in_window)
    share = float(rules.get('min_action_share', 0.30))
    if action_row['coarse'] < window_peak * share:
        raise ValueError(
            f'The declared action at {action:.2f}s is only '
            f'{action_row["coarse"] / window_peak:.0%} of the payoff-window peak; '
            f'put the action on the real peak: ' + str(moment.get('name')))
    low = float(rules.get('min_active_fraction', 0.012))
    high = float(rules.get('max_active_fraction', 0.72))
    if not low <= action_row['active_fraction'] <= high:
        raise ValueError(
            f'The action covers {action_row["active_fraction"]:.0%} of the frame; '
            f'expected a local object change between {low:.0%} and {high:.0%}, not a '
            f'global camera move or a still frame: ' + str(moment.get('name')))

    def legible(row, label):
        values = _legibility(row['right'], row['mask'])
        # Mean brightness is not a gate: GTA 6 has real night scenes and a dark
        # shot is still legible. Contrast plus the mostly-black test below decide
        # legibility in any light.
        if permission:
            if values['luminance'] < MIN_DARK_SCENE_LUMINANCE:
                raise ValueError(
                    f'{label} frame is effectively black ({values["luminance"]:.0f}/255); '
                    'no recorded permission can make an empty frame show the happening: '
                    + str(moment.get('name')))
            return values
        if values['contrast'] < float(rules.get('min_contrast', 38.0)):
            raise ValueError(
                f'{label} frame is too flat to see the happening '
                f'(contrast {values["contrast"]:.0f}): ' + str(moment.get('name')))
        if values['dark_fraction'] > float(rules.get('max_dark_fraction', 0.72)):
            raise ValueError(
                f'{label} frame is mostly black '
                f'({values["dark_fraction"]:.0%} below 25/255); a death screen or '
                f'black frame is not a visible consequence: ' + str(moment.get('name')))
        return values

    action_light = legible(action_row, 'Action')
    consequence_row = _nearest(samples, consequence)
    consequence_light = legible(consequence_row, 'Consequence')

    # The consequence must be a settled change, not just more camera shake.
    settle_limit = action_row['coarse'] * float(rules.get('settle_ratio', 0.78))
    settle_until = min(edited_length(moment), consequence + float(rules.get('settle_window_seconds', 1.2)))
    settled = [row for row in samples
               if consequence - 0.1 <= row['mid'] <= settle_until and row['coarse'] <= settle_limit]
    if not settled:
        raise ValueError(
            f'Motion never settles after the action ({action_row["coarse"]:.1f} peak); '
            f'the cut must show the consequence, not end on movement: '
            + str(moment.get('name')))

    before_row = _nearest(samples, onset)
    state_change = float(np.abs(consequence_row['right'] - before_row['left'])[before_row['mask'] > 0].mean())
    if state_change < float(rules.get('min_state_change', 4.0)):
        raise ValueError(
            f'Before and after frames barely differ (state change {state_change:.1f}); '
            f'nothing visible actually happened: ' + str(moment.get('name')))

    # The action centre must be inside the crop the renderer will use.
    centre_x = action_row['centre'][0]
    if centre_x is None:
        raise ValueError('Could not locate the action centre: ' + str(moment.get('name')))
    if moment.get('framing') != 'contain':
        import payoff_audit
        layout = moment.get('layout') or ('split' if (moment.get('face_crop') or source.get('face_crop')) else 'full')
        box = (1080, 960) if layout == 'split' else (1080, 1920)
        focus, origin = payoff_audit.expected_focus({**moment, 'layout': layout}, source, samples, single=False)
        low, high = payoff_audit.focus_window(focus, source['width'], source['height'], *box)
        margin = 0.02
        if not low + margin <= centre_x <= high - margin:
            raise ValueError(
                f'The action sits at {centre_x:.0%} of the frame but the crop shows '
                f'{low:.0%}–{high:.0%}; centre the subject or use contain: '
                + str(moment.get('name')))

    return {
        'rank': moment.get('rank'),
        'type': happening['type'],
        'onset': round(onset, 3),
        'action': round(action, 3),
        'consequence': round(consequence, 3),
        'clip_seconds': round(edited_length(moment), 3),
        'payoff_window': [round(window[0], 3), round(window[1], 3)],
        'action_coarse': round(action_row['coarse'], 2),
        'window_peak': round(window_peak, 2),
        'action_share': round(action_row['coarse'] / window_peak, 3),
        'active_fraction': round(action_row['active_fraction'], 3),
        'action_centre': [round(centre_x, 3), round(action_row['centre'][1], 3)],
        'action_luminance': round(action_light['luminance'], 1),
        'action_contrast': round(action_light['contrast'], 1),
        'consequence_luminance': round(consequence_light['luminance'], 1),
        'consequence_contrast': round(consequence_light['contrast'], 1),
        'state_change': round(state_change, 2),
        'settled_seconds': round(settled[0]['mid'], 3),
        'before': happening['before'],
        'after': happening['after'],
        'observation': happening['observation'],
        'dark_scene': bool(permission),
        'dark_scene_instruction': (permission or {}).get('instruction'),
    }


def audit(moment, source, rules=None):
    """Measure one clip and return its happening report, or raise."""
    merged = {**DEFAULT_RULES, **(rules or {})}
    happening, onset, action, consequence, _ = _check_declaration(moment, merged)
    samples = _samples(moment, source, int(merged.get('sample_fps', 8)))
    report = _check_metrics(samples, happening, onset, action, consequence,
                            moment, source, merged)
    report['version'] = VERSION
    report['passed'] = True
    return report


def require(moment, source, rules=None):
    """Validation entry point; raises with the exact unsupported criterion."""
    return audit(moment, source, rules)
