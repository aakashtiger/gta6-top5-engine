"""Hard gate for a teachable item, with the context that makes it teachable.

The first lesson gate asked whether a manifest contained four-word phrases for
"learned", "how" and "result", and looked for a verb anywhere in the item. That
is why five items shipped where only one taught anything:

  * a beach brawl passed as "you can duck a melee swing" - true of every
    fight, useful to nobody, and the clip began with the fight already over;
  * a timed shooting range passed as "the range is a timed challenge" - a
    description of a screen, not a decision the viewer can make;
  * a deadlift passed as "the deadlift is the gym's main strength lift" - a
    tautology, and the footage never showed the setup that makes the lift work.

The gate now asks the three questions a viewer asks:

  1. WHEN would I need this?      lesson.trigger, a situation the viewer
                                 recognises ("when your car is on its roof").
  2. WHAT do I do, and WHY is that not the obvious thing?
                                 lesson.how + lesson.why_not_obvious. The
                                 second field is what kills "beach brawl":
                                 if there is no wrong default to correct,
                                 there is no lesson.
  3. DID IT WORK, and where else does it apply?
                                 lesson.result + lesson.applies_to, plus the
                                 context block that proves the footage starts
                                 on the situation, not in the middle of it.

`context` is measured, not narrated:

    "context": {
      "starts_at": 0.0,
      "problem": "the car is on its roof, wheels in the air",
      "onset": 2.2,
      "consequence": 4.4,
      "ends_at": 7.8,
      "observation": "frame 0 shows the roof and the empty road around it"
    }

The cut must open within `opens_by_seconds` of the situation, keep at least
`min_context_seconds` of setup before the action, hold `min_tail_seconds`
after the consequence, and its onset/consequence must agree with the measured
`happening` block. A clip that starts mid-action now fails even when its
narration is perfect.

Nothing here inspects pixels: the frame-level evidence stays in happening.py
and payoff_audit.py. This module refuses text that does not describe a
decision, and geometry that cannot show one.
"""
from __future__ import annotations

import re

LESSON_FIELDS = ('kind', 'trigger', 'learned', 'how', 'result',
                 'why_not_obvious', 'applies_to')
LESSON_KINDS = ('mechanic', 'setting', 'tip', 'system', 'method', 'rule')
MIN_WORDS = {
    'trigger': 4,
    'learned': 5,
    'how': 4,
    'result': 4,
    'why_not_obvious': 6,
    'applies_to': 3,
    'problem': 4,
    'observation': 6,
}
DEFAULTS = {
    'opens_by_seconds': 0.6,
    'min_context_seconds': 2.0,
    'min_tail_seconds': 0.8,
    'min_distinct_ratio': 0.55,
}

# Words that carry no subject on their own. Kept deliberately small: a lesson
# about a "range" or an "atm" must keep those words.
_STOP = set("""
a an the and or but if then than that this these those of in on at to from for
with without into onto over under up down out off about around across through
is are was were be been being it its you your yours i me my we our they their
he she his her them us can could will would should may might must do does did
just so as not no yes very really more most less least all any some each every
one two three four five what when where which who how why there here also only
""".split())

_CAPABILITY = re.compile(
    r"\b(?:can|could|lets? you|allows?|unlocks?|gives? you|makes? it|so you|"
    r"you'll|you will|you're able|enables?|means you)\b", re.I)
_CONDITION = re.compile(
    r"\b(?:when|whenever|if|once|after|before|while|any time|anytime)\b", re.I)
_DEFAULT_THINKING = re.compile(
    r"\b(?:most|players?|people|you'd|you would|instead|think|assume|"
    r"believe|call|buy|reload|respawn|leave|walk away|ignore|don't know|"
    r"do not know|nobody|never|looks like|seems)\b", re.I)
_IMPERATIVE = re.compile(
    r"^(?:walk|stand|push|pull|grab|take|open|close|press|hold|tap|use|drive|"
    r"steal|buy|sell|bank|equip|eat|drink|set|change|turn|pick|enter|store|"
    r"save|invest|bet|avoid|escape|hide|jump|climb|throw|duck|block|aim|"
    r"shoot|fire|load|fill|mix|place|put|cut|add|remove|clean|wash|fold|"
    r"attach|hook|tie|hang|mount|slide|rotate|lift|lower|raise|drop|follow|"
    r"keep|leave|start|finish|check|measure|choose|select|swap|replace)\b",
    re.I)
_VAGUE = re.compile(
    r"^(?:in (?:gta|the game|this game|the video)|sometimes|this|it|there|"
    r"here|things|stuff|moments?|gameplay)\b", re.I)
_DEFINITION = re.compile(
    r"^(?:the|a|an)\s+(\w+(?:\s+\w+){0,3})\s+is\s+(?:the|a|an)\s+", re.I)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", str(text or '').lower())


def _content(text: str) -> list[str]:
    return [word.strip("'") for word in _words(text) if word.strip("'") not in _STOP]


def _stem(word: str) -> str:
    """A cheap match key: five characters, so push/pushes/pushed agree."""
    word = word.strip("'")
    return word[:5] if len(word) > 5 else word


def _overlap(left: list[str], right: list[str]) -> int:
    """How many distinct stems the two lists share."""
    return len({_stem(word) for word in left} & {_stem(word) for word in right})


def _jaccard(left: list[str], right: list[str]) -> float:
    a = {_stem(word) for word in left}
    b = {_stem(word) for word in right}
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _duration(moment: dict) -> float:
    cuts = moment.get('cuts') or [[moment.get('start', 0.0), moment.get('end', 0.0)]]
    try:
        return round(sum(float(b) - float(a) for a, b in cuts), 3)
    except (TypeError, ValueError):
        return 0.0


def _rules(contract: dict | None) -> dict:
    selection = (contract or {}).get('selection') or {}
    lesson = dict(selection.get('lesson') or {})
    for key, value in DEFAULTS.items():
        lesson.setdefault(key, value)
    return lesson


def _context_problem(moment: dict, context: dict, issues: list[str]) -> None:
    """The situation must be the measured before-state, not a second claim."""
    happening = moment.get('happening') or {}
    if not isinstance(happening, dict) or not happening:
        return
    before = _content(happening.get('before', ''))
    problem = _content(context.get('problem', ''))
    if before and problem and _overlap(before, problem) < 2:
        issues.append('the context problem and the measured before-state describe '
                      'different situations; make them the same event')
    for field in ('onset', 'consequence'):
        if context.get(field) is None or happening.get(field) is None:
            continue
        try:
            if abs(float(context[field]) - float(happening[field])) > 0.4:
                issues.append(f'context.{field} and the measured happening disagree '
                              f'({context[field]} vs {happening[field]})')
        except (TypeError, ValueError):
            issues.append(f'context.{field} must be a number of seconds')


def lesson(moment: dict, contract: dict | None = None) -> dict:
    """Audit one item. Returns a report row; `passed` is the hard gate."""
    block = moment.get('lesson')
    if not isinstance(block, dict):
        block = {}
    rules = _rules(contract)
    kinds = tuple(str(kind).lower() for kind in (rules.get('kinds') or LESSON_KINDS))
    fields = {key: str(block.get(key) or '').strip() for key in LESSON_FIELDS}
    narration = str(moment.get('narration') or '')
    context = moment.get('context') if isinstance(moment.get('context'), dict) else {}
    duration = _duration(moment)
    issues: list[str] = []

    # ---- 1. the text of a decision --------------------------------------
    kind = fields['kind'].lower()
    if kind not in kinds:
        issues.append(f'name the lesson kind ({"/".join(kinds)})')
    for key in ('trigger', 'learned', 'how', 'result', 'why_not_obvious', 'applies_to'):
        if len(_words(fields[key])) < MIN_WORDS[key]:
            issues.append(f'lesson.{key} needs at least {MIN_WORDS[key]} words')

    trigger_ok = bool(_CONDITION.search(fields['trigger']) or
                      re.search(r"\byou|your\b", fields['trigger'], re.I))
    if fields['trigger'] and not trigger_ok:
        issues.append('lesson.trigger must name the situation the viewer is in '
                      '("when/if/once ..."), not a topic')
    if _VAGUE.search(fields['trigger']):
        issues.append('lesson.trigger is a topic, not a situation the viewer recognises')

    learned_ok = bool(_CAPABILITY.search(fields['learned']))
    if fields['learned'] and not learned_ok:
        issues.append('lesson.learned must state a capability ("you can ...", '
                      '"this lets you ..."), not a definition')
    if _DEFINITION.search(fields['learned']):
        issues.append('lesson.learned is a tautology ("X is the X"); say what the '
                      'viewer can now do that they could not before')

    imperative = bool(_IMPERATIVE.search(fields['how']))
    if fields['how'] and not imperative:
        issues.append('lesson.how must start with the action the viewer takes '
                      '("walk to ..., hold ..., open ...")')

    why = fields['why_not_obvious']
    if why:
        if _jaccard(_content(why), _content(fields['learned'])) > 0.6:
            issues.append('lesson.why_not_obvious repeats the lesson; name the wrong '
                          'thing a player would do or assume without it')
        if not _DEFAULT_THINKING.search(why):
            issues.append('lesson.why_not_obvious must name the default behaviour it '
                          'corrects (most players ..., you would ..., instead ...)')

    if fields['applies_to']:
        fresh = set(_content(fields['applies_to'])) - set(_content(fields['learned'])) \
            - set(_content(fields['trigger']))
        if not fresh and not re.search(r"\b(any|every|other|same|all)\b", fields['applies_to'], re.I):
            issues.append('lesson.applies_to adds nothing; say where else the lesson holds')

    # ---- 2. the footage shows the situation -----------------------------
    starts = context.get('starts_at')
    onset = context.get('onset')
    consequence = context.get('consequence')
    ends = context.get('ends_at', duration)
    opens_by = float(rules['opens_by_seconds'])
    min_context = float(rules['min_context_seconds'])
    min_tail = float(rules['min_tail_seconds'])
    geometry_ok = True
    if not context:
        geometry_ok = False
        issues.append('add the context block: where the situation starts, the problem '
                      'on screen, the action onset and the consequence')
    else:
        try:
            starts = float(starts)
            onset = float(onset)
            consequence = float(consequence)
            ends = float(ends)
        except (TypeError, ValueError):
            geometry_ok = False
            issues.append('context needs numeric starts_at, onset, consequence and ends_at')
        else:
            if starts > opens_by:
                geometry_ok = False
                issues.append(f'the item opens {starts:.2f}s in; start on the situation '
                              f'(within {opens_by:.1f}s) so the viewer sees the problem')
            if onset - starts < min_context:
                geometry_ok = False
                issues.append(f'only {onset - starts:.2f}s of setup before the action; keep '
                              f'at least {min_context:.1f}s so the method is visible')
            if ends - consequence < min_tail:
                geometry_ok = False
                issues.append(f'the item ends {ends - consequence:.2f}s after the consequence; '
                              f'hold at least {min_tail:.1f}s so the result lands')
            if duration and ends > duration + 0.05:
                geometry_ok = False
                issues.append(f'context.ends_at {ends:.2f}s is past the {duration:.2f}s item')
            if consequence <= onset:
                geometry_ok = False
                issues.append('context.consequence must come after context.onset')
            for key in ('problem', 'observation'):
                if len(_words(context.get(key, ''))) < MIN_WORDS[key]:
                    issues.append(f'context.{key} needs at least {MIN_WORDS[key]} words')
            _context_problem(moment, context, issues)

    # ---- 3. the narration says it ---------------------------------------
    narration_ok = bool(narration.strip())
    if not narration_ok:
        issues.append('the lesson must be spoken in the item narration')
    else:
        spoken = _content(narration)
        head = spoken[:max(1, int(len(spoken) * 0.5))]
        if fields['trigger'] and _overlap(head, _content(fields['trigger'])) < 2:
            issues.append('the narration does not set up the situation (lesson.trigger) '
                          'before the action')
        if fields['how'] and _overlap(spoken, _content(fields['how'])) < 1:
            issues.append('the narration never names the action (lesson.how) it asks for')
        if fields['result'] and _overlap(spoken, _content(fields['result'])) < 2:
            issues.append('the narration does not name the result the footage lands')

    flags = {
        'kind': kind in kinds,
        'trigger': trigger_ok and not _VAGUE.search(fields['trigger']),
        'capability': learned_ok and not _DEFINITION.search(fields['learned']),
        'how': imperative,
        'non_obvious': bool(why) and _jaccard(_content(why), _content(fields['learned'])) <= 0.6
        and bool(_DEFAULT_THINKING.search(why)),
        'scope': bool(fields['applies_to']),
        'context': geometry_ok,
        'narrated': narration_ok,
    }
    score = round(100 * sum(flags.values()) / len(flags))
    return {
        'rank': moment.get('rank'),
        'name': moment.get('name', ''),
        'kind': kind,
        'lesson': {key: fields[key] for key in LESSON_FIELDS},
        'context': {key: context.get(key) for key in
                    ('starts_at', 'problem', 'onset', 'consequence', 'ends_at', 'observation')},
        'duration': duration,
        'flags': flags,
        'score': score,
        'passed': not issues,
        'issues': issues,
    }


def audit(moments: list[dict], contract: dict | None = None) -> dict:
    """The whole script: every item teaches something different."""
    items = [lesson(moment, contract) for moment in moments]
    issues: list[str] = []
    for item in items:
        if not item['passed']:
            head = f"rank {item['rank']}" + (f" ({item['name']})" if item['name'] else '')
            issues.append(head + ': ' + '; '.join(item['issues']))
    # Five items that teach the same thing are one item repeated. Compared on
    # the decision, not the wording: trigger + learned.
    threshold = float(_rules(contract)['min_distinct_ratio'])
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a = _content(items[i]['lesson']['trigger'] + ' ' +
                         items[i]['lesson']['learned'])
            b = _content(items[j]['lesson']['trigger'] + ' ' +
                         items[j]['lesson']['learned'])
            ratio = _jaccard(a, b)
            if ratio > threshold:
                issues.append(f"rank {items[i]['rank']} and rank {items[j]['rank']} teach "
                              f'the same lesson ({ratio:.0%} overlap); replace one with a '
                              'different decision')
    scores = [item['score'] for item in items]
    report = {
        'passed': not issues and bool(items),
        'label': 'lesson_context',
        'score': round(sum(scores) / len(scores)) if scores else 0,
        'items': items,
        'issues': issues,
    }
    return report


def require(moments: list[dict], contract: dict | None = None) -> dict:
    """Hard gate used by validate: raise with every failing item named."""
    report = audit(moments, contract)
    if not report['passed']:
        raise ValueError('Lesson/context check failed: ' + ' | '.join(report['issues']))
    return report


def summary(moment: dict) -> str:
    """One line for the critic and the build log."""
    block = moment.get('lesson') or {}
    when = block.get('trigger') or 'no trigger'
    learned = block.get('learned') or 'no lesson'
    return f'{when} -> {learned}'
