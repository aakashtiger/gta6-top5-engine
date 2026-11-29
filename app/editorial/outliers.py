"""Source-relative outlier ranking for discovery.

Raw view counts rank channel size, not the idea. A 400k video on a 2m-follower
channel is a normal day; a 400k video on a 4k channel found something copyable.
Borrowed from the YouTube and Instagram packs' ``swipe.py``: group by channel,
require at least four posts for a median, rank by multiple over that median, and
report what over-indexes in the top third.

The minimum-sample rule is deliberate. Two posts do not make a median, so a thin
channel is reported as skipped rather than scored. Items without a baseline stay
in ``unclassified`` instead of disappearing.
"""
from __future__ import annotations

import re
from statistics import median

STOP = set('''a an the and or but for to of in on at with from by is are was were be been
this that these those it its as you your my our we i he she they them his her their
gta 6 vi grand theft auto shorts short video new best top'''.split())
WORD = re.compile(r'[a-z0-9]+')


def _channel(item):
    for key in ('channel', 'creator', 'uploader', 'author', 'account'):
        value = item.get(key)
        if value:
            return str(value).strip()
    return None


def _views(item, metric):
    metrics = item.get('metrics') or {}
    for value in (metrics.get(metric), item.get(metric)):
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if number >= 0:
            return number
    return None


def _tokens(text):
    return {word for word in WORD.findall(str(text or '').lower())
            if len(word) > 2 and word not in STOP}


def rank(items, min_sample=4, metric='views'):
    """Score items by multiple over their own channel median.

    Returns ranked, unclassified and skipped groups plus a top-third over-index
    report. The input ordering is untouched; callers decide whether the multiple
    replaces or only annotates their existing traction order.
    """
    rows = []
    for item in items or []:
        channel = _channel(item)
        views = _views(item, metric)
        rows.append({'item': item, 'channel': channel, 'views': views})
    grouped = {}
    for row in rows:
        if row['channel']:
            grouped.setdefault(row['channel'], []).append(row)
    skipped, baselines = [], {}
    for channel, group in grouped.items():
        values = [row['views'] for row in group if row['views'] is not None]
        if len(values) < max(2, int(min_sample)):
            skipped.append({'channel': channel, 'posts_with_' + metric: len(values),
                            'reason': f'needs at least {max(2, int(min_sample))} posts for a median'})
            continue
        base = median(values)
        if base <= 0:
            skipped.append({'channel': channel, 'posts_with_' + metric: len(values),
                            'reason': 'channel median is zero'})
            continue
        baselines[channel] = base
    ranked, unclassified = [], []
    for row in rows:
        base = baselines.get(row['channel'])
        if row['views'] is None:
            unclassified.append({**row['item'], 'outlier': {
                'multiple': None, 'channel_median': None, 'reason': 'no measured ' + metric}})
            continue
        if not base:
            unclassified.append({**row['item'], 'outlier': {
                'multiple': None, 'channel_median': None,
                'reason': 'channel has no usable median' if row['channel'] else 'no channel identity'}})
            continue
        ranked.append({**row['item'], 'outlier': {
            'multiple': round(row['views'] / base, 2),
            'channel_median': round(base, 2),
            'metric': metric,
        }})
    ranked.sort(key=lambda row: row['outlier']['multiple'], reverse=True)
    return {
        'ranked': ranked,
        'unclassified': unclassified,
        'skipped_channels': skipped,
        'over_index': over_index(ranked),
        'min_sample': int(min_sample),
        'note': 'Multiple over the channel median is the signal. Unclassified rows are not ranked.',
    }


def over_index(ranked):
    """Words that appear more often in the top third than in the rest."""
    if len(ranked) < 4:
        return []
    cut = max(1, len(ranked) // 3)
    top = ranked[:cut]
    rest = ranked[cut:]
    top_counts, rest_counts = {}, {}
    for item in top:
        for token in _tokens(item.get('title')):
            top_counts[token] = top_counts.get(token, 0) + 1
    for item in rest:
        for token in _tokens(item.get('title')):
            rest_counts[token] = rest_counts.get(token, 0) + 1
    rows = []
    for token, count in top_counts.items():
        if count < 2:
            continue
        top_share = count / cut
        rest_share = rest_counts.get(token, 0) / max(1, len(rest))
        if top_share > rest_share:
            rows.append({'token': token, 'top_third': count, 'rest': rest_counts.get(token, 0),
                         'lift': round(top_share / rest_share, 2) if rest_share else None})
    rows.sort(key=lambda row: (row['lift'] or 999, row['top_third']), reverse=True)
    return rows[:8]
