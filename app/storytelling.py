"""Narrative quality checks for five-things commentary.

The measured reference items are micro-stories, not feature announcements:
claim -> situation -> turn -> consequence. A flat "and then" list of features
reads like captions and loses the viewer after the hook.

`audit()` turns that shape into an inspectable report; `check_script()` is the
hard gate used by `top5_engine.validate`. The rules and the reasoning behind
them are documented in `top5/STORYTELLING.md`.
"""
from __future__ import annotations

import re

# A turn changes the direction of the item: obstacle, reversal, or consequence.
# "and then" is deliberately excluded; it is the anti-pattern, not a turn.
_TURN = re.compile(
    r"\b(?:but|until|so|because|instead|however|though|although|luckily|"
    r"unfortunately|surprisingly|actually|turns out|ended up|which means|"
    r"that way|except|only|even though)\b",
    re.I,
)
_THEN = re.compile(r"(?<!and )\bthen\b", re.I)

# Something in the world or for the player changed. Kept deliberately broad: the
# gate is a floor, not a style judge.
_OUTCOME = re.compile(
    r"\b(?:ended up|end up|got|gets|getting|made|makes|making|destroy(?:ed|s)?|"
    r"escape(?:d|s)?|died|dies|killed|kills|lost|lose|loses|kept|keep|keeps|"
    r"sold|sell|sells|flew|fly|flies|exploded|explodes|locked|locks|"
    r"showed up|shows up|let (?:me|you|him|her|them)|saved|saves|cost|costs|"
    r"earned|earns|paid|pays|flipped|flips|smashed|smashes|ripped|rips|"
    r"caught|catches|found|finds|took off|takes off|disappeared|disappears|"
    r"worked|works|helped|helps|prevented|prevents|avoided|avoids|failed|"
    r"fails|succeeded|succeeds|arrested|arrests|wrecked|wrecks|damaged|"
    r"damages|broke|breaks|burned|burns|stole|steals|robbed|robs|shot|shoots|"
    r"hit|hits|crashed|crashes|landed|lands|fell|falls|ran|runs|drove|drives|"
    r"handed|hands|split up|splits up|switched|switches|dropped|drops|"
    r"picked up|picks up|stuck|stays|turned|turns|became|becomes|changed|"
    r"changes)\b",
    re.I,
)
_PERSONAL = re.compile(r"\b(?:i|i'm|i've|i'd|i'll|my|me|we|our|you|your|you're|you've)\b", re.I)
_CONCRETE = re.compile(
    r"(?:\d|\$|%|\b(?:car|truck|bike|vehicle|door|gate|safe|atm|store|shop|"
    r"building|house|room|wall|window|street|road|forest|beach|bridge|"
    r"helicopter|cop|cops|police|officer|gun|pistol|shotgun|knife|bag|duffel|"
    r"cash|money|wallet|phone|outfit|uniform|alarm|camera|cctv|button|truck|"
    r"crane|forklift|machine|boat|plane|train|cliff|roof|water|fire|blood|"
    r"face|hand|leg|arm|body|crew|guard|clerk|driver|passenger|partner|npc|"
    r"pedestrian|wanted level|star)(?:s|es)?\b)",
    re.I,
)
_DISCOVERY = re.compile(
    r"\b(?:i didn't know|i don't know|i found out|i learned|i discovered|"
    r"turns out|i wasn't sure|i didn't think|at least for me|for me|so far|"
    r"i think|probably|might|maybe|if anybody knows|let me know)\b",
    re.I,
)
_AND_THEN = re.compile(r"\band then\b", re.I)
_PROPER = re.compile(r"(?<!^)(?<!\. )\b[A-Z][a-z]{2,}\b")


def _has_concrete(text: str) -> bool:
    return bool(_CONCRETE.search(text) or _PROPER.search(text))


def analyse(text: str) -> dict:
    """Return the beat report for one item's narration."""
    raw = str(text or '')
    low = raw.lower()
    flags = {
        'turn': bool(_TURN.search(raw) or _THEN.search(raw)),
        'outcome': bool(_OUTCOME.search(raw)),
        'personal': bool(_PERSONAL.search(raw)),
        'concrete': _has_concrete(raw),
        'discovery': bool(_DISCOVERY.search(raw)),
    }
    score = (30 * flags['turn'] + 35 * flags['outcome'] +
             20 * flags['personal'] + 15 * flags['concrete'])
    issues = []
    if not flags['turn']:
        issues.append('no turn: connect the setup to the result with but/until/so/instead')
    if not flags['outcome']:
        issues.append('no consequence: say what actually changed in the world or for the player')
    if not flags['personal']:
        issues.append('no personal voice: use I/you so the viewer is inside the event')
    if not flags['concrete']:
        issues.append('no concrete detail: add a number, place, or named object')
    if _AND_THEN.search(raw):
        issues.append("replace 'and then' with but/therefore")
    passed = flags['turn'] and flags['outcome'] and flags['personal'] and score >= 75
    return {
        'words': len(low.split()),
        'flags': flags,
        'score': score,
        'passed': passed,
        'issues': issues,
    }


def audit(moments: list[dict]) -> dict:
    """Audit the five items as a script. Never raises; returns evidence."""
    items = []
    for moment in moments:
        report = analyse(moment.get('narration', ''))
        report['rank'] = moment.get('rank')
        report['name'] = moment.get('name', '')
        items.append(report)
    discoveries = sum(1 for item in items if item['flags']['discovery'])
    failures = [item for item in items if not item['passed']]
    issues = []
    if failures:
        for item in failures:
            issues.append(f"rank {item['rank']}: " + '; '.join(item['issues']))
    if not discoveries:
        issues.append('whole script needs one honest discovery or uncertainty '
                      '("I didn\'t know", "I found out", "turns out", "for me", "so far")')
    scores = [item['score'] for item in items]
    return {
        'passed': not issues,
        'score': round(sum(scores) / len(scores)) if scores else 0,
        'items': items,
        'discoveries': discoveries,
        'issues': issues,
    }


def check_script(moments: list[dict]) -> dict:
    """Hard gate: every item tells a micro-story and the script admits discovery."""
    report = audit(moments)
    if not report['passed']:
        raise ValueError('Five-things story check failed: ' + ' | '.join(report['issues']))
    return report


def lint_script(moments: list[dict], max_words: int | None = None) -> dict:
    """Register and length lint that applies to every narrated format.

    The banned filler connective is universal: no script should chain "and then".
    Sentence length is **per format**, because a lesson line and a product demo
    are not the same sentence. A pack opts in by setting
    ``script.max_sentence_words``; without it the length check is skipped, so a
    kitchen roundup is not failed for a longer demo sentence it never promised
    to avoid.
    """
    issues = []
    rows = []
    for moment in moments:
        text = str(moment.get('narration') or '')
        sentences = [s for s in re.split(r'(?<=[.!?])\s+', text.strip()) if s.strip()]
        long_sentences = ([s for s in sentences if len(s.split()) > int(max_words)]
                          if max_words else [])
        if _AND_THEN.search(text):
            issues.append(f"rank {moment.get('rank')}: replace 'and then' with but/therefore/so")
        for sentence in long_sentences:
            issues.append(f"rank {moment.get('rank')}: {len(sentence.split())}-word sentence; "
                          f'keep it to {int(max_words)}: {sentence[:60]}')
        rows.append({'rank': moment.get('rank'), 'words': len(text.split()),
                     'long_sentences': len(long_sentences),
                     'and_then': bool(_AND_THEN.search(text))})
    return {'passed': not issues, 'label': 'script_lint', 'items': rows,
            'max_sentence_words': int(max_words) if max_words else None,
            'issues': issues}


def require_lint(moments: list[dict], max_words: int | None = None) -> dict:
    """Raise when the universal lint, or an opted-in sentence cap, fails."""
    report = lint_script(moments, max_words=max_words)
    if not report['passed']:
        raise ValueError('Narration lint failed: ' + ' | '.join(report['issues']))
    return report


def _first_sentence(text: str) -> str:
    parts = re.split(r'(?<=[.!?])\s+', str(text or '').strip(), maxsplit=1)
    return parts[0] if parts and parts[0] else ''


def _visible_proof(moment: dict) -> tuple[bool, str]:
    """Proof is a recorded visible change, not a second narration line."""
    for key in ('proof', 'payoff_observation', 'visual_observation'):
        value = str(moment.get(key) or '').strip()
        if value and _OUTCOME.search(value):
            return True, key
    return False, ''


def claim_proof(moment: dict) -> dict:
    """One listicle item: a stated claim, visible proof, and a landed result.

    The old gate accepted a turn and an outcome anywhere in the narration. That
    let a flat feature announcement pass while nothing on screen demonstrated the
    claim. This gate asks for the three things a viewer can actually check:
    the claim being made, the footage that proves it, and the result it produced.
    """
    narration = str(moment.get('narration') or '')
    claim = str(moment.get('claim') or _first_sentence(narration)).strip()
    proof_ok, proof_source = _visible_proof(moment)
    result = str(moment.get('result') or moment.get('consequence') or '').strip()
    result_ok = bool(result) or bool(_OUTCOME.search(_first_sentence(narration)))
    flags = {
        'claim': bool(claim) and len(claim.split()) >= 3,
        'proof': proof_ok,
        'result': result_ok,
        'discovery': bool(_DISCOVERY.search(narration)),
    }
    issues = []
    if not flags['claim']:
        issues.append('no claim: state the thing the viewer will learn in the first sentence')
    if not flags['proof']:
        issues.append('no visible proof: record a payoff/observation where the claim visibly changes something')
    if not flags['result']:
        issues.append('no result: say what changed for the player, the world or the chase')
    score = 40 * flags['claim'] + 35 * flags['proof'] + 25 * flags['result']
    return {
        'words': len(narration.split()),
        'flags': flags,
        'claim': claim,
        'proof_source': proof_source,
        'score': score,
        'passed': all(flags[key] for key in ('claim', 'proof', 'result')),
        'issues': issues,
    }


def _claim_report(moments: list[dict], *, require_discovery: bool, label: str) -> dict:
    items = []
    for moment in moments:
        value = claim_proof(moment)
        value['rank'] = moment.get('rank')
        value['name'] = moment.get('name', '')
        items.append(value)
    discoveries = sum(1 for item in items if item['flags']['discovery'])
    issues = []
    for item in items:
        if not item['passed']:
            issues.append(f"rank {item['rank']}: " + '; '.join(item['issues']))
    if require_discovery and not discoveries:
        issues.append('whole script needs one honest discovery or uncertainty '
                      '("I didn\'t know", "I found out", "turns out", "for me", "so far")')
    scores = [item['score'] for item in items]
    return {
        'passed': not issues and bool(items),
        'label': label,
        'score': round(sum(scores) / len(scores)) if scores else 0,
        'items': items,
        'discoveries': discoveries,
        'issues': issues,
    }


def check_claim_proof(moments: list[dict]) -> dict:
    """Hard gate for the five-things listicle: claim -> visible proof -> result."""
    value = _claim_report(moments, require_discovery=True, label='claim_proof_result')
    if not value['passed']:
        raise ValueError('Five-things claim/proof/result check failed: ' + ' | '.join(value['issues']))
    return value


def check_explainer(moments: list[dict]) -> dict:
    """Hard gate for an explainer: every step must be demonstrated, not asserted."""
    value = _claim_report(moments, require_discovery=False, label='explainer_claim_proof_result')
    if not value['passed']:
        raise ValueError('Explainer claim/proof/result check failed: ' + ' | '.join(value['issues']))
    return value


# A transferable lesson is the point of the five-things format: a mechanic,
# setting, tip or system the viewer could use in their own game. A dramatic
# moment with no lesson is not selectable, however strong the footage.
LESSON_KINDS = ('mechanic', 'setting', 'tip', 'system')
_INSTRUCTION = re.compile(
    r"\b(?:you can|you'll|you will|if you|to get|to make|to earn|to keep|"
    r"how to|use the|press|hold|tap|open the|equip|eat|work out|drive|steal|"
    r"buy|sell|bank|withdraw|deposit|set|change|turn on|turn off|grab|take|"
    r"pick|walk into|enter|store|save|invest|bet|launder|avoid|escape)\b",
    re.I,
)
_TEACHABLE = re.compile(
    r"\b(?:setting|mechanic|system|option|ability|stat|meter|bar|skill|method|"
    r"trick|tip|strategy|route|location|shop|store|atm|gym|safehouse|garage|"
    r"app|phone|menu|button|slider|toggle)\b",
    re.I,
)


def lesson(moment: dict) -> dict:
    """One listicle item must teach something the viewer could use.

    The first repair only asked for a claim, proof and result. A clip of a bike
    stepping out at low speed could satisfy that while teaching nothing. This
    gate asks the editorial question the format promises: what did the viewer
    learn, how does it work, and what does it change on screen?
    """
    block = moment.get('lesson')
    if not isinstance(block, dict):
        block = {}
    kind = str(block.get('kind') or moment.get('lesson_kind') or '').strip().lower()
    learned = str(block.get('learned') or moment.get('learned') or '').strip()
    how = str(block.get('how') or moment.get('lesson_how') or '').strip()
    result = str(block.get('result') or block.get('payoff')
                 or moment.get('lesson_result') or '').strip()
    narration = str(moment.get('narration') or '')
    text = ' '.join((learned, how, result, narration))
    flags = {
        'kind': kind in LESSON_KINDS,
        'learned': len(learned.split()) >= 4,
        'how': len(how.split()) >= 4,
        'result': len(result.split()) >= 3 or bool(_OUTCOME.search(result)),
        'transferable': bool(_INSTRUCTION.search(text) or _TEACHABLE.search(learned)),
        'narrated': bool(narration.strip()),
    }
    issues = []
    if not flags['kind']:
        issues.append('name the lesson kind (mechanic/setting/tip/system)')
    if not flags['learned']:
        issues.append('state what the viewer learns in at least four words')
    if not flags['how']:
        issues.append('describe the visible how in at least four words')
    if not flags['result']:
        issues.append('state the result the lesson produces on screen')
    if not flags['transferable']:
        issues.append('make the lesson transferable: a tip, setting, method or mechanic, not a one-off moment')
    if not flags['narrated']:
        issues.append('the lesson must be spoken in the item narration')
    score = (25 * flags['kind'] + 25 * flags['learned'] + 25 * flags['how']
             + 15 * flags['result'] + 10 * flags['transferable'])
    return {
        'rank': moment.get('rank'),
        'name': moment.get('name', ''),
        'kind': kind,
        'learned': learned,
        'how': how,
        'result': result,
        'flags': flags,
        'score': score,
        'passed': all(flags.values()),
        'issues': issues,
    }


def check_lesson(moments: list[dict]) -> dict:
    """Hard gate for the five-things listicle: every item teaches a lesson."""
    items = [lesson(moment) for moment in moments]
    issues = [f"rank {item['rank']}: " + '; '.join(item['issues'])
              for item in items if not item['passed']]
    scores = [item['score'] for item in items]
    report = {
        'passed': not issues and bool(items),
        'label': 'lesson',
        'score': round(sum(scores) / len(scores)) if scores else 0,
        'items': items,
        'issues': issues,
    }
    if not report['passed']:
        raise ValueError('Five-things lesson check failed: ' + ' | '.join(issues))
    return report


def check_peak(scores: dict) -> bool:
    """The countdown's rank 1 must be the strongest moment, not just labelled 1.

    Peak-first and peak-end only work when the cold open and the final item are
    genuinely the biggest change. Keys may be ints or strings.
    """
    normalised = {int(k): float(v) for k, v in (scores or {}).items()}
    if not normalised:
        raise ValueError('Ranked episodes need editorial scores for every moment')
    top = max(normalised.values())
    if normalised.get(1, -1) < top:
        raise ValueError('Rank 1 must be the strongest moment (highest editorial score); '
                         'reorder the list or replace #1')
    return True

