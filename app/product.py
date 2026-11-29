"""Hard gate for a demonstrated product, the product-roundup counterpart of lesson.py.

A kitchen, baby or garden roundup fails in a different way from a game listicle.
The common failure is a product held up to the camera while the narrator reads
the box: the claim is spoken, the product is shown, and nothing in the frame
proves it works. The second failure is a price that the footage never shows.

So each item declares:

    "product": {
      "name": "the product as it is branded on screen",
      "claim": "what it promises to do",
      "demo": "the job being done on camera",
      "result": "what the frame shows afterwards",
      "price_seen": "$19.99" or "not shown",
      "verdict": "the honest one-line judgement"
    }

and the same `context` block a lesson uses: the product on screen before use,
at least `min_context_seconds` of idle/setup, then the demonstration, then the
result held for `min_tail_seconds`. A clip that opens with the job half done is
refused for the same reason a lesson clip is: the viewer cannot see what the
product was like before.

Nothing here inspects pixels. `happening.py` measures the state change; this
module refuses a claim that has no demonstrable result in the text or a cut that
cannot contain one.
"""
from __future__ import annotations

import re

import lesson as lesson_gate

FIELDS = ('name', 'claim', 'demo', 'result', 'verdict')
MIN_WORDS = {'name': 1, 'claim': 4, 'demo': 5, 'result': 4, 'verdict': 4}
PRICE_SHOWN = re.compile(r'(?:[$£€₹]\s?\d|\b\d+(?:[.,]\d+)?\s?(?:usd|eur|gbp|inr|rs|dollars?|pounds?|euros?)\b)', re.I)
PRICE_NONE = re.compile(r'^(?:not shown|none|no price|price not shown|unknown)$', re.I)
PROMISE = re.compile(
    r"\b(?:makes?|turns?|cuts?|cleans?|holds?|keeps?|fits?|removes?|slices?|"
    r"chops?|stores?|washes?|dries?|cooks?|blends?|grinds?|steams?|heats?|"
    r"cools?|freezes?|opens?|seals?|locks?|attaches?|mounts?|hangs?|folds?|"
    r"wipes?|scrubs?|soaks?|absorbs?|protects?|supports?|carries?|weighs?|"
    r"measures?|saves?|replaces?|lasts?|works?)\b", re.I)
DEFAULTS = {
    'opens_by_seconds': 0.8,
    'min_context_seconds': 1.5,
    'min_tail_seconds': 1.0,
    'min_distinct_ratio': 0.6,
}


def _rules(contract: dict | None) -> dict:
    product = dict(((contract or {}).get('selection') or {}).get('product') or {})
    for key, value in DEFAULTS.items():
        product.setdefault(key, value)
    return product


def _duration(moment: dict) -> float:
    return lesson_gate._duration(moment)


def item(moment: dict, contract: dict | None = None) -> dict:
    """Audit one product item. `passed` is the hard gate."""
    block = moment.get('product')
    if not isinstance(block, dict):
        block = {}
    rules = _rules(contract)
    fields = {key: str(block.get(key) or '').strip() for key in FIELDS}
    price = str(block.get('price_seen') or '').strip()
    narration = str(moment.get('narration') or '')
    context = moment.get('context') if isinstance(moment.get('context'), dict) else {}
    duration = _duration(moment)
    issues: list[str] = []

    for key in FIELDS:
        if len(lesson_gate._words(fields[key])) < MIN_WORDS[key]:
            issues.append(f'product.{key} needs at least {MIN_WORDS[key]} words')
    if fields['claim'] and not PROMISE.search(fields['claim']):
        issues.append('product.claim must name the job the product promises to do')
    if fields['demo'] and not lesson_gate._IMPERATIVE.search(fields['demo']):
        issues.append('product.demo must describe the job being done on camera')
    if fields['result'] and lesson_gate._jaccard(
            lesson_gate._content(fields['result']),
            lesson_gate._content(fields['claim'])) > 0.8:
        issues.append('product.result repeats the claim; say what the frame shows afterwards')
    if not price:
        issues.append('product.price_seen must state the price or "not shown"')
    elif not (PRICE_SHOWN.search(price) or PRICE_NONE.match(price)):
        issues.append('product.price_seen must be the price on screen or "not shown"')

    # ---- the cut contains the before, the job and the result -------------
    geometry_ok = True
    if not context:
        geometry_ok = False
        issues.append('add the context block: the product on screen before use, the '
                      'demonstration and the result')
    else:
        try:
            starts = float(context.get('starts_at'))
            onset = float(context.get('onset'))
            consequence = float(context.get('consequence'))
            ends = float(context.get('ends_at', duration))
        except (TypeError, ValueError):
            geometry_ok = False
            issues.append('context needs numeric starts_at, onset, consequence and ends_at')
        else:
            if starts > float(rules['opens_by_seconds']):
                geometry_ok = False
                issues.append(f'the item opens {starts:.2f}s in; start on the product so the '
                              'viewer sees what it is like before use')
            if onset - starts < float(rules['min_context_seconds']):
                geometry_ok = False
                issues.append(f'only {onset - starts:.2f}s before the demonstration; keep at '
                              f'least {float(rules["min_context_seconds"]):.1f}s')
            if ends - consequence < float(rules['min_tail_seconds']):
                geometry_ok = False
                issues.append(f'the item ends {ends - consequence:.2f}s after the result; hold at '
                              f'least {float(rules["min_tail_seconds"]):.1f}s')
            if duration and ends > duration + 0.05:
                geometry_ok = False
                issues.append(f'context.ends_at {ends:.2f}s is past the {duration:.2f}s item')
            for key in ('problem', 'observation'):
                if len(lesson_gate._words(context.get(key, ''))) < \
                        lesson_gate.MIN_WORDS[key]:
                    issues.append(f'context.{key} needs at least '
                                  f'{lesson_gate.MIN_WORDS[key]} words')
            lesson_gate._context_problem(moment, context, issues)

    # ---- the narration sells the demonstration, not the box -------------
    narrated = bool(narration.strip())
    if not narrated:
        issues.append('the demonstration must be spoken in the item narration')
    else:
        spoken = lesson_gate._content(narration)
        name_words = lesson_gate._content(fields['name'])
        if name_words and lesson_gate._overlap(spoken, name_words) < 1:
            issues.append('the narration never names the product')
        if fields['claim'] and lesson_gate._overlap(spoken, lesson_gate._content(fields['claim'])) < 2:
            issues.append('the narration does not state the claim the clip demonstrates')
        if fields['result'] and lesson_gate._overlap(spoken, lesson_gate._content(fields['result'])) < 2:
            issues.append('the narration does not name the result the clip shows')

    flags = {
        'fields': all(len(lesson_gate._words(fields[key])) >= MIN_WORDS[key] for key in FIELDS),
        'promise': bool(PROMISE.search(fields['claim'])),
        'demo': bool(lesson_gate._IMPERATIVE.search(fields['demo'])),
        'price': bool(price) and bool(PRICE_SHOWN.search(price) or PRICE_NONE.match(price)),
        'context': geometry_ok,
        'narrated': narrated,
    }
    return {
        'rank': moment.get('rank'),
        'name': fields['name'] or moment.get('name', ''),
        'product': {**fields, 'price_seen': price},
        'context': {key: context.get(key) for key in
                    ('starts_at', 'problem', 'onset', 'consequence', 'ends_at', 'observation')},
        'duration': duration,
        'flags': flags,
        'score': round(100 * sum(flags.values()) / len(flags)),
        'passed': not issues,
        'issues': issues,
    }


def audit(moments: list[dict], contract: dict | None = None) -> dict:
    items = [item(moment, contract) for moment in moments]
    issues: list[str] = []
    for row in items:
        if not row['passed']:
            head = f"rank {row['rank']}" + (f" ({row['name']})" if row['name'] else '')
            issues.append(head + ': ' + '; '.join(row['issues']))
    seen = {}
    for row in items:
        key = ' '.join(lesson_gate._content(row['product']['name']))
        if key and key in seen:
            issues.append(f"rank {seen[key]} and rank {row['rank']} demonstrate the same "
                          'product; five items need five products')
        seen.setdefault(key, row['rank'])
    scores = [row['score'] for row in items]
    return {
        'passed': not issues and bool(items),
        'label': 'product_demo',
        'score': round(sum(scores) / len(scores)) if scores else 0,
        'items': items,
        'issues': issues,
    }


def require(moments: list[dict], contract: dict | None = None) -> dict:
    report = audit(moments, contract)
    if not report['passed']:
        raise ValueError('Product demonstration check failed: ' + ' | '.join(report['issues']))
    return report
