"""Beat and pacing lint for spoken scripts.

Borrowed in shape from the Instagram pack's ``beats.py``: estimate each line at
the format's words-per-second rate, stack the timecodes, and flag a hook that
lands late, a beat that runs long, a run of abstract lines, filler openings and a
length miss.

This is a linter, not a judge. It returns evidence for a human or agent to look
at; only a format that explicitly sets ``script.pacing_enforce`` may turn a
finding into a failed build.
"""
from __future__ import annotations

import re

FILLER = re.compile(
    r"^\s*(?:hey|hi|hello|what(?:'s|s) up|welcome back|in this video|"
    r"today i|before we start|make sure to subscribe|smash that)\b", re.I)
CONCRETE = re.compile(
    r'(?:\d|\$|%|\b(?:car|truck|bike|road|street|bridge|roof|wall|door|window|'
    r'water|fire|gun|bag|cash|phone|pan|pot|knife|board|bowl|oven|sink|tap|'
    r'plant|soil|seed|leaf|pot|gadget|price|dollar|ounce|gram|minute|second|'
    r'hand|face|leg|arm|body|police|cop|npc|player|product|box|bottle|jar)\b)', re.I)
SIGNPOST = re.compile(r"\b(?:here'?s|watch|look|this is|check)\b", re.I)


def lint(lines, words_per_second=3.0, hook_max_seconds=3.0,
         max_beat_seconds=4.0, target_seconds=None):
    """Return a beat sheet plus findings for one script.

    ``lines`` may be strings or dicts with ``text`` and an optional ``role``
    (``hook`` for the opening line). The estimate is a plan, not a measurement;
    the rendered narration is checked separately by the audio audit.
    """
    rate = float(words_per_second or 3.0)
    if rate <= 0:
        raise ValueError('words_per_second must be positive')
    rows, findings = [], []
    elapsed = 0.0
    for index, line in enumerate(lines):
        if isinstance(line, dict):
            text = str(line.get('text') or '')
            role = line.get('role') or ('hook' if index == 0 else 'item')
        else:
            text = str(line or '')
            role = 'hook' if index == 0 else 'item'
        words = len(text.split())
        seconds = round(words / rate, 2)
        start, end = round(elapsed, 2), round(elapsed + seconds, 2)
        elapsed = end
        item_flags = []
        if role == 'hook' and seconds > hook_max_seconds:
            item_flags.append('hook_lands_late')
            findings.append({'line': index, 'code': 'hook_lands_late',
                             'detail': f'opening line is {seconds:.1f}s at {rate:g} w/s; '
                                       f'it must land inside {hook_max_seconds:g}s'})
        if seconds > max_beat_seconds:
            item_flags.append('beat_too_long')
            findings.append({'line': index, 'code': 'beat_too_long',
                             'detail': f'line {index + 1} runs {seconds:.1f}s; split it or cut words'})
        if index == 0 and FILLER.search(text):
            item_flags.append('filler_opening')
            findings.append({'line': index, 'code': 'filler_opening',
                             'detail': 'opens with a greeting or channel business instead of the event'})
        if not CONCRETE.search(text) and not SIGNPOST.search(text):
            item_flags.append('abstract')
        rows.append({'line': index, 'role': role, 'text': text, 'words': words,
                     'start': start, 'end': end, 'seconds': seconds, 'flags': item_flags})
    for index in range(len(rows) - 2):
        window = rows[index:index + 3]
        if all('abstract' in row['flags'] for row in window):
            findings.append({'line': index, 'code': 'abstract_run',
                             'detail': 'three consecutive lines carry no concrete object, number or place'})
            break
    if target_seconds:
        low, high = float(target_seconds[0]), float(target_seconds[1])
        if not low <= elapsed <= high:
            findings.append({'line': None, 'code': 'length_miss',
                             'detail': f'script plans {elapsed:.1f}s; format window is {low:g}-{high:g}s'})
    return {
        'words_per_second': rate,
        'lines': rows,
        'total_words': sum(row['words'] for row in rows),
        'estimated_seconds': round(elapsed, 2),
        'findings': findings,
        'ok': not findings,
        'note': 'Plan only. The rendered narration duration is measured by the audio audit.',
    }


def enforce(report, where='script'):
    """Turn findings into an error for formats that opt into pacing as a gate."""
    if report.get('ok'):
        return report
    found = '; '.join(f"{row['code']}: {row['detail']}" for row in report.get('findings') or [])
    raise ValueError(f'{where} pacing failed: {found}')
