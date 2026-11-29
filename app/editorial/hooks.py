"""A flag-only hook scorer.

The YouTube pack's ``hookscore.py`` measures five dimensions and reports 60% mean
plus 40% weakest link. Its own published validation is the reason this stays a
linter: it separated deliberately bad hooks from real ones (AUC about 0.83) but
barely separated one creator's hits from their misses (AUC about 0.56). A high
score is not a promise and a low score is not a verdict.

Our ranked formats open on a visual payoff, so they do not run this. Formats with
a spoken hook (kitchen finds, news, garden hacks) may set ``script.hook_lint``.
"""
from __future__ import annotations

import re

CONCRETE = re.compile(
    r'(?:\d|\$|%|\b(?:pan|knife|board|oven|sink|tap|plant|soil|seed|tool|gadget|'
    r'price|minute|second|ounce|gram|car|truck|road|game|update|console|phone)\b)', re.I)
ADDRESS = re.compile(r"\b(?:you|your|you're|you've)\b", re.I)
PERSONAL = re.compile(r"\b(?:I|I'm|I've|my|we|our)\b", re.I)
STAKES = re.compile(
    r'\b(?:save|saves|lost|lose|cost|costs|waste|wasted|never|stop|avoid|'
    r'before|after|fixed|broken|failed|works|worked|guarantee|risk|cheap|'
    r'expensive|price|minutes|hours)\b', re.I)
CURIOSITY = re.compile(
    r"\b(?:why|how|what|until|nobody|secret|turns out|actually|nobody tells|"
    r"here'?s|this)\b", re.I)


def _score(text, target_words=12):
    words = len(text.split())
    specificity = 5 if CONCRETE.search(text) else (2 if len(text) > 40 else 0)
    address = 5 if ADDRESS.search(text) else (4 if PERSONAL.search(text) else 1)
    stakes = 5 if STAKES.search(text) else (2 if CURIOSITY.search(text) else 0)
    curiosity = 5 if CURIOSITY.search(text) else (2 if text.rstrip().endswith('?') else 0)
    if words <= target_words:
        brevity = 5
    elif words <= target_words * 1.5:
        brevity = 3
    else:
        brevity = 1
    dims = {'specificity': specificity, 'address': address, 'stakes': stakes,
            'curiosity': curiosity, 'brevity': brevity}
    mean = sum(dims.values()) / len(dims)
    weakest_name = min(dims, key=dims.get)
    score = round(60 * (mean / 5) + 40 * (dims[weakest_name] / 5))
    return dims, weakest_name, score


def score_hook(text, target_words=12):
    """Score one spoken hook and say what to look at again. Never raises."""
    raw = str(text or '').strip()
    if not raw:
        return {'text': raw, 'words': 0, 'score': 0, 'weakest': 'specificity',
                'dimensions': {}, 'verdict': 'empty', 'advice': ['write the hook first'],
                'note': 'Advisory only; the score is not a prediction.'}
    dims, weakest, score = _score(raw, target_words=target_words)
    advice = {
        'specificity': 'name the object, number or place instead of a category',
        'address': 'put the viewer in the sentence with you or your',
        'stakes': 'say what changes, costs or gets fixed',
        'curiosity': 'open a question the clip will actually answer',
        'brevity': f'cut it to about {target_words} words so it lands inside the open',
    }.get(weakest)
    if score >= 70:
        verdict = 'strong'
    elif score >= 50:
        verdict = 'rework'
    else:
        verdict = 'weak'
    return {'text': raw, 'words': len(raw.split()), 'score': score,
            'weakest': weakest, 'dimensions': dims, 'verdict': verdict,
            'advice': [advice] if advice else [],
            'note': 'Advisory only; the score is not a prediction of reach.'}
