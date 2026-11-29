"""Platform packaging lint: caption preview, hashtags, title and disclosure.

The Instagram pack's measurable rules are kept: the feed shows roughly the first
125 characters before "... more", five hashtags is its house norm, and disclosure
must be visible. These are warnings unless a platform limit is actually violated
(2,200 characters on Instagram), because our own measured caption style still
wins over a generic checklist.
"""
from __future__ import annotations

import re

HASHTAG = re.compile(r'(?<!\w)#[A-Za-z0-9_]+')
SLOP = re.compile(
    r'\b(?:delve|unlock(?:s|ed|ing)?|elevate|game[- ]?changer|revolutionary|'
    r'seamless(?:ly)?|leverage|transformative|must[- ]?have)\b', re.I)
DISCLOSURE = re.compile(
    r'(?:not affiliated|fan edit|synthetic narration|ai[- ]generated|'
    r'generated narration|affiliate|sponsored)', re.I)


def _finding(code, severity, detail):
    return {'code': code, 'severity': severity, 'detail': detail}


def lint_caption(text, preview_chars=125, hashtags=5, max_chars=2200,
                 disclosure_required=True):
    """Check one caption against the visible feed window and platform limits."""
    raw = str(text or '')
    collapsed = ' '.join(raw.split())
    tags = HASHTAG.findall(raw)
    findings = []
    if len(raw) > max_chars:
        findings.append(_finding('caption_too_long', 'error',
                                 f'{len(raw)} characters; platform limit is {max_chars}'))
    if len(collapsed) > preview_chars:
        cut = collapsed[:preview_chars]
        findings.append(_finding('preview_cut', 'warn',
                                 f'the feed preview ends at "{cut}..." before the sentence is done'))
    if len(tags) != hashtags:
        findings.append(_finding('hashtag_count', 'warn',
                                 f'{len(tags)} hashtags; the format expects {hashtags}'))
    if disclosure_required and not DISCLOSURE.search(raw):
        findings.append(_finding('missing_disclosure', 'error',
                                 'caption does not state the synthetic/affiliate/fan-edit disclosure'))
    slop = sorted({match.group(0).lower() for match in SLOP.finditer(raw)})
    if slop:
        findings.append(_finding('slop_vocabulary', 'warn',
                                 'generic marketing words: ' + ', '.join(slop)))
    if '\u2014' in raw:
        findings.append(_finding('em_dash', 'warn',
                                 'em dash present; use a full stop or a comma unless the house style allows it'))
    return {
        'chars': len(raw),
        'preview_chars': preview_chars,
        'preview': collapsed[:preview_chars],
        'hashtags': tags,
        'findings': findings,
        'ok': not any(row['severity'] == 'error' for row in findings),
        'note': 'Warnings are editorial; errors are platform or disclosure limits.',
    }


def lint_title(title, max_chars=60):
    """Check a title for length and obvious packaging mistakes."""
    raw = str(title or '').strip()
    findings = []
    if not raw:
        findings.append(_finding('empty_title', 'error', 'title is empty'))
    if len(raw) > max_chars:
        findings.append(_finding('title_too_long', 'warn',
                                 f'{len(raw)} characters; feed titles are usually cut near {max_chars}'))
    letters = [char for char in raw if char.isalpha()]
    if letters and sum(1 for char in letters if char.isupper()) / len(letters) > 0.9:
        findings.append(_finding('all_caps', 'warn',
                                 'the whole title is capitals; the channel title already supplies emphasis'))
    if raw.endswith(('.', '!')):
        findings.append(_finding('terminal_punctuation', 'warn',
                                 'drop the terminal punctuation; it reads like a sentence, not a title'))
    if re.search(r'\b(?:click|subscribe|like and)\b', raw, re.I):
        findings.append(_finding('channel_business', 'warn',
                                 'the title asks for engagement instead of naming the promise'))
    return {'title': raw, 'chars': len(raw), 'findings': findings,
            'ok': not any(row['severity'] == 'error' for row in findings),
            'note': 'Advisory except for an empty title.'}
