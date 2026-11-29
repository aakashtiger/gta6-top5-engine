"""Post-publish metrics with an explicit vocabulary and an honesty rule.

The repos measure the things raw views cannot answer: hold at 3 seconds, sends
per reach, non-follower reach and follows per reach. Those numbers only exist if
the platform returns them. This module defines each metric once, computes what
the recorded samples actually support, and names the reason for every gap.

Do not turn these into gates until they are calibrated on our own channel.
"""
from __future__ import annotations

from datetime import datetime, timezone

DEFINITIONS = {
    'hold_at_3s': {
        'label': 'Hold at 3 seconds',
        'formula': 'viewers still watching at 3s / starts',
        'why': 'Separates a hook leak from a later drop-off.',
        'source': 'platform retention report',
    },
    'sends_per_reach': {
        'label': 'Sends per reach',
        'formula': 'sends / accounts reached',
        'why': 'A distribution signal that is less confounded by follower count than views.',
        'source': 'Instagram insights',
    },
    'non_follower_reach': {
        'label': 'Non-follower reach',
        'formula': 'non-follower accounts reached / total accounts reached',
        'why': 'Shows whether the idea travelled outside the existing audience.',
        'source': 'Instagram insights',
    },
    'follows_per_reach': {
        'label': 'Follows per reach',
        'formula': 'follows / accounts reached',
        'why': 'A conversion signal, not a reach signal.',
        'source': 'Instagram insights',
    },
    'views_per_hour': {
        'label': 'Views per hour',
        'formula': '(latest views - first views) / hours between samples',
        'why': 'Separates a live post from a stalled one; one sample cannot measure it.',
        'source': 'two or more recorded samples',
    },
    'outlier_multiple': {
        'label': 'Outlier multiple',
        'formula': 'post views / creator median views',
        'why': 'Ranks the idea rather than the size of the account.',
        'source': 'at least four posts from the same creator',
    },
}

SAMPLE_KEYS = {
    'hold_at_3s': ('hold_at_3s',),
    'sends_per_reach': ('sends', 'reach'),
    'non_follower_reach': ('non_follower_reach', 'reach'),
    'follows_per_reach': ('follows', 'reach'),
    'views_per_hour': ('views',),
    'outlier_multiple': ('channel_median',),
}


def _moment(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def vocabulary():
    """The report shape, independent of whether any value exists yet."""
    return [{'id': key, **row} for key, row in DEFINITIONS.items()]


def summarize(samples):
    """Compute only the metrics the samples support, and name every gap."""
    rows = sorted([row for row in samples or [] if isinstance(row, dict)],
                  key=lambda row: str(row.get('observed_at') or ''))
    latest = rows[-1] if rows else {}
    measured, unmeasured = {}, []

    def present(metric):
        keys = SAMPLE_KEYS[metric]
        if metric == 'outlier_multiple':
            if latest.get('channel_median') and latest.get('views') is not None:
                base = _number(latest.get('channel_median'))
                views = _number(latest.get('views'))
                if base:
                    return round(views / base, 2)
            return None
        if metric == 'hold_at_3s':
            value = _number(latest.get('hold_at_3s'))
            return value
        if metric == 'views_per_hour':
            if len(rows) < 2:
                return None
            first, last = rows[0], rows[-1]
            first_views, last_views = _number(first.get('views')), _number(last.get('views'))
            first_at, last_at = _moment(first.get('observed_at')), _moment(last.get('observed_at'))
            if None in (first_views, last_views, first_at, last_at) or last_at <= first_at:
                return None
            return round((last_views - first_views) / ((last_at - first_at).total_seconds() / 3600), 2)
        if all(latest.get(key) is not None for key in keys):
            reach = _number(latest.get('reach'))
            if metric == 'sends_per_reach':
                sends = _number(latest.get('sends'))
                return round(sends / reach, 4) if reach and sends is not None else None
            if metric == 'non_follower_reach':
                value = _number(latest.get('non_follower_reach'))
                return round(value / reach, 4) if reach and value is not None else None
            if metric == 'follows_per_reach':
                follows = _number(latest.get('follows'))
                return round(follows / reach, 4) if reach and follows is not None else None
        return None

    for metric in DEFINITIONS:
        value = present(metric)
        if value is None:
            unmeasured.append({'metric': metric, 'why': _why(metric, rows)})
        else:
            measured[metric] = value
    return {
        'measured': measured,
        'unmeasured': unmeasured,
        'definitions': vocabulary(),
        'samples': len(rows),
        'note': 'A metric appears only when the platform returned the fields it needs.',
    }


def _why(metric, rows):
    if not rows:
        return 'no sample has been recorded'
    if metric == 'hold_at_3s':
        return 'the platform has not returned a 3-second retention value'
    if metric == 'views_per_hour':
        return 'needs two samples with views and timestamps'
    if metric == 'outlier_multiple':
        return 'needs this post and a creator median of at least four posts'
    return 'the sample is missing ' + ' and '.join(SAMPLE_KEYS[metric])
