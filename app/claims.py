"""Exact on-screen claims must name the frame that carries them.

Motion gates answer "is something visible and legible here". They do not answer
"does the narration's number actually appear on screen". A clip can pass every
motion check while the HUD says 0/10 and the script says ten of ten. That is how
a false step survived validation.

This gate is deliberately narrow: it only fires on exact numeric claims
(currency, ``100k`` amounts, ``N of N`` / ``N/N`` fractions, or word amounts such
as "three hundred thousand dollars"). A moment that makes one must declare:

    "proof": {
      "time": 8.44,                 # seconds on the edited clip
      "shows": "$301,200",          # the glyphs the frame must carry
      "text": "The sale popup reads $301,200 at the counter."
    }

Validation checks the time is inside the clip and that every claimed number is
present in ``shows``. The build exports that exact frame at full resolution and
``review`` requires the reviewer to transcribe it, so the number is read from
pixels by a human before the export can be marked ready.
"""
from __future__ import annotations

import re

UNITS = {
    'zero': 0, 'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5,
    'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'eleven': 11,
    'twelve': 12, 'thirteen': 13, 'fourteen': 14, 'fifteen': 15,
    'sixteen': 16, 'seventeen': 17, 'eighteen': 18, 'nineteen': 19,
    'twenty': 20, 'thirty': 30, 'forty': 40, 'fifty': 50, 'sixty': 60,
    'seventy': 70, 'eighty': 80, 'ninety': 90,
}
SCALES = {'hundred': 100, 'thousand': 1000, 'million': 1000000}
MONEY = {'dollars', 'dollar', 'grand', 'bucks', 'k'}
SCALE_WORDS = set(SCALES)
MONEY_WORDS = set(MONEY)
WORD_RE = re.compile(r"[a-z0-9]+", re.I)


def _number_from_words(words):
    total = 0
    current = 0
    seen = False
    for word in words:
        if word in UNITS:
            current += UNITS[word]
            seen = True
        elif word in SCALES:
            scale = SCALES[word]
            if scale == 100:
                current = max(1, current) * scale
            else:
                total += max(1, current) * scale
                current = 0
            seen = True
        elif word == 'and':
            continue
    return total + current if seen else None


def _clean_amount(text):
    try:
        return float(text.replace(',', ''))
    except ValueError:
        return None


def tokens(text):
    """Numeric claims as comparable strings: '301200', '10/10', '110000'."""
    value = str(text or '')
    found = set()
    # $301,200 / 100k / 1.2m
    for match in re.finditer(r'\$\s?([\d,]+(?:\.\d+)?)\s*([km])?', value, re.I):
        amount = _clean_amount(match.group(1))
        if amount is None:
            continue
        suffix = (match.group(2) or '').lower()
        amount *= 1000 if suffix == 'k' else (1000000 if suffix == 'm' else 1)
        found.add(str(int(round(amount))))
    for match in re.finditer(r'\b(\d+(?:\.\d+)?)\s*([km])\b', value, re.I):
        amount = _clean_amount(match.group(1))
        if amount is None:
            continue
        amount *= 1000 if match.group(2).lower() == 'k' else 1000000
        found.add(str(int(round(amount))))
    for match in re.finditer(r'\b(\d+)\s*(?:of|/)\s*(\d+)\b', value, re.I):
        found.add(f'{int(match.group(1))}/{int(match.group(2))}')
    # Word fractions: "ten of ten", "four of four".
    for match in re.finditer(r'\b([a-z]+)\s+of\s+([a-z]+)\b', value, re.I):
        left, right = match.group(1).lower(), match.group(2).lower()
        if left in UNITS and right in UNITS:
            found.add(f'{UNITS[left]}/{UNITS[right]}')
    # Word amounts with a scale or a money word nearby.
    raw = WORD_RE.findall(value.lower())
    run = []
    for index, word in enumerate(raw):
        if word in UNITS or word in SCALES or word == 'and':
            run.append(word)
            continue
        if run:
            amount = _number_from_words(run)
            nearby = set(raw[max(0, index - 2):index + 2])
            if amount and (SCALE_WORDS.intersection(run) or MONEY_WORDS.intersection(nearby)):
                found.add(str(int(amount)))
            run = []
    if run:
        amount = _number_from_words(run)
        nearby = set(raw[-2:])
        if amount and (SCALE_WORDS.intersection(run) or MONEY_WORDS.intersection(nearby)):
            found.add(str(int(amount)))
    return found


def require(moment):
    """Return a report, or raise when a numeric claim has no readable proof."""
    speech = ' '.join(str(moment.get(key) or '')
                      for key in ('narration', 'payoff_observation', 'visual_observation'))
    claimed = tokens(speech)
    proof = moment.get('proof')
    if not claimed:
        return {'rank': moment.get('rank'), 'required': False,
                'claims': [], 'note': 'No exact numeric claim to prove.'}
    if not isinstance(proof, dict):
        raise ValueError(
            'Numeric claim ' + ', '.join(sorted(claimed)) + ' needs a proof frame '
            '{time, shows, text}: ' + str(moment.get('name')))
    length = sum(float(b) - float(a) for a, b in (moment.get('cuts') or [[moment['start'], moment['end']]]))
    try:
        when = float(proof['time'])
    except (KeyError, TypeError, ValueError):
        raise ValueError('Proof frame needs a numeric time: ' + str(moment.get('name'))) from None
    if not 0 <= when <= length - 0.05:
        raise ValueError(
            f'Proof frame at {when:.2f}s sits outside the {length:.2f}s clip; '
            'put it on the frame that shows the number: ' + str(moment.get('name')))
    shown = str(proof.get('shows') or '').strip()
    if not shown:
        raise ValueError('Proof frame must name the glyphs it shows: ' + str(moment.get('name')))
    if len(str(proof.get('text') or '').split()) < 5:
        raise ValueError('Describe the proof frame in at least five words: ' + str(moment.get('name')))
    found = tokens(shown)
    missing = claimed - found
    if missing:
        raise ValueError(
            'Proof frame shows ' + shown + ' but the script claims '
            + ', '.join(sorted(missing)) + ': ' + str(moment.get('name')))
    return {'rank': moment.get('rank'), 'required': True, 'claims': sorted(claimed),
            'proof_time': when, 'shows': shown, 'passed': True}
