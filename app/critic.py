"""Deterministic criticism for edits, reviews and source reuse.

The renderer can produce a file that is technically valid and still wrong: a
portrait crop that cuts the payoff, narration over the original punchline, a
review signed against a different export, a second upload of an event that was
already used. Each existing gate catches some of those; this module checks the
whole edit at once and records every failure it finds instead of stopping at the
first.

The critic never renders, publishes or invents evidence. It reads the manifest
and the actual project files, returns a report, and leaves the decision to the
caller. ``require()`` is the hard form used by the build and review paths.

Critic loops are bounded on purpose. A failed clip gets at most two rebuilds and
a failed export at most two rebuilds (``failures.MAX_RETRIES``); after that the
inputs must change. There is no unbounded "try again until it passes" loop.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import failures

ROUND = 3


def _read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def _digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def _check(rows, ident, passed, detail, **extra):
    rows.append({'id': ident, 'passed': bool(passed), 'detail': str(detail), **extra})


def report(checks, *, stage, subject):
    failed = [row for row in checks if not row['passed']]
    return {
        'stage': stage,
        'subject': str(subject),
        'passed': not failed,
        'checks': checks,
        'failures': failed,
        'passed_count': len(checks) - len(failed),
        'check_count': len(checks),
    }


def project_report(project, sha, expected_ranks, rows, *, stage):
    """Confirm the saved reviews belong to this exact export."""
    if stage != 'review' or not project:
        return
    project = Path(project)
    for name in ('audio-review.json', 'visual-review.json'):
        path = project / name
        if not path.is_file():
            _check(rows, f'review:{name}', False, f'{name} is missing for the current export')
            continue
        value = _read(path)
        if value.get('passed') is not True:
            _check(rows, f'review:{name}', False, f'{name} did not pass')
        elif value.get('export_sha256') != sha:
            _check(rows, f'review:{name}', False,
                   f'{name} was signed for a different export; re-review the current file')
        else:
            _check(rows, f'review:{name}', True, f'{name} matches the current export')
    visual = project / 'visual-review.json'
    if visual.is_file():
        value = _read(visual)
        scenes = value.get('scenes') or []
        ranks = {int(scene.get('rank')) for scene in scenes if str(scene.get('rank', '')).isdigit()}
        if ranks != set(expected_ranks):
            _check(rows, 'review:scenes', False,
                   f'visual review covers ranks {sorted(ranks)}, expected {sorted(expected_ranks)}')
        elif any(not str(scene.get('observation') or '').strip()
                 or not str(scene.get('payoff_observation') or '').strip()
                 for scene in scenes):
            _check(rows, 'review:scenes', False,
                   'every scene needs an observation and a payoff observation')
        else:
            _check(rows, 'review:scenes', True,
                   f'all {len(scenes)} scenes have observations and payoff observations')


def duration_check(total, contract, rows, *, label='edit'):
    """Duration is a guide, not a gate.

    The user's rule: a video may land a little long or a little short as long as
    every required beat is actually there. Ranges stay recorded so a very odd
    runtime stays visible, but they never fail an edit whose content passed.
    """
    if total is None:
        return
    low, high = (contract or {}).get('duration_seconds') or [0, 10 ** 6]
    within = float(low) - 0.05 <= float(total) <= float(high) + 0.05
    detail = f'{label} runs {float(total):.1f}s; the guide is {float(low):g}-{float(high):g}s'
    if not within:
        detail += ' (outside the guide; kept because the required content is all there)'
    _check(rows, 'duration', True, detail, advisory=True, within_guide=within)


def plan_checks(plan, rows, *, continuous=False):
    """Narration must not sit on top of the event's own payoff."""
    if not plan:
        return
    for moment in plan.get('moments') or []:
        if moment.get('cold_open'):
            continue
        window = moment.get('payoff_window')
        if not window:
            continue
        start = float(moment.get('narration_offset') or 0)
        length = float(moment.get('narration_duration') or 0)
        if continuous or length <= 0 or moment.get('narration_present') is False:
            continue
        end = start + length
        a, b = float(window[0]), float(window[1])
        overlap = max(a, start) < min(b, end)
        name = moment.get('name') or f'rank {moment.get("rank")}'
        _check(rows, f'narration-overlap:{name}', not overlap,
               f'{name}: voice runs {start:.2f}-{end:.2f}s over payoff {a:.2f}-{b:.2f}s')


def framing_checks(source, moment, rows, *, label=None):
    """Split facecam footage, full-frame gameplay, and nothing in between."""
    name = label or moment.get('name') or str(moment.get('source'))
    observed = source.get('face_camera')
    if observed is None:
        _check(rows, f'framing:{name}', False,
               f'{name}: face_camera was not recorded from the frames')
        return
    crop = moment.get('face_crop') or source.get('face_crop')
    layout = moment.get('layout') or ('split' if crop else 'full')
    if observed:
        if source.get('streamer') is False:
            _check(rows, f'framing:{name}', False,
                   f'{name}: face_camera is true but streamer is false')
            return
        if not crop:
            _check(rows, f'framing:{name}', False,
                   f'{name}: streamer footage needs an inspected facecam crop')
            return
        if len(crop) != 4 or any(not isinstance(value, int) for value in crop):
            _check(rows, f'framing:{name}', False,
                   f'{name}: face_crop must be four integer pixel values')
            return
        x, y, w, h = crop
        width, height = int(source.get('width') or 0), int(source.get('height') or 0)
        inside = x >= 0 and y >= 0 and w >= 120 and h >= 80 and x + w <= width and y + h <= height
        if not inside:
            _check(rows, f'framing:{name}', False,
                   f'{name}: face_crop {crop} is outside the {width}x{height} source frame')
            return
        _check(rows, f'framing:{name}', layout == 'split',
               f'{name}: streamer footage must use the facecam-top / gameplay-bottom split')
        return
    if crop:
        _check(rows, f'framing:{name}', False,
               f'{name}: no facecam was observed, so a face crop is stale')
    elif layout != 'full':
        _check(rows, f'framing:{name}', False,
               f'{name}: no facecam: keep full-frame gameplay')
    else:
        _check(rows, f'framing:{name}', True, f'{name}: full-frame gameplay')


def overlay_checks(source, moment, rows, *, label=None):
    """Reject footage that arrives with somebody else's packaging baked in."""
    name = label or moment.get('name') or str(moment.get('source'))
    burned = [key for key in ('burned_overlay', 'burned_in_overlay', 'watermark', 'captions_burned')
              if source.get(key)]
    tampered = [key for key in ('added_narration', 'added_music', 'reposted_with_commentary',
                                'compilation_reupload')
                if source.get(key)]
    local = moment.get('source_overlay') or moment.get('burned_overlay')
    if burned:
        _check(rows, f'overlay:{name}', False,
               f'{name}: source carries burned-in {", ".join(burned)}; choose a clean capture')
    elif tampered:
        _check(rows, f'overlay:{name}', False,
               f'{name}: source has {", ".join(tampered)}; it is not clean primary audio')
    elif local:
        _check(rows, f'overlay:{name}', False,
               f'{name}: the selected window contains a source overlay or watermark')
    else:
        _check(rows, f'overlay:{name}', True, f'{name}: no recorded overlay or audio tampering')


def event_checks(moments, rows, *, taken_events=None):
    seen = set()
    taken = {str(value) for value in (taken_events or []) if value}
    for moment in moments:
        key = moment.get('event_key')
        name = moment.get('name') or str(moment.get('source'))
        if not key:
            _check(rows, f'event:{name}', False, f'{name}: no real event key')
        elif key in seen:
            _check(rows, f'event:{name}', False,
                   f'{name}: the event key {key!r} is repeated inside this edit')
        elif key in taken:
            _check(rows, f'event:{name}', False,
                   f'{name}: the event {key!r} was already used in another output')
        else:
            _check(rows, f'event:{name}', True, f'{name}: event {key!r} is distinct')
        if key:
            seen.add(key)


def _story_checks(episode, rows, contract=None):
    content_type = episode.get('content_type')
    if content_type not in ('five_things', 'explainer'):
        return
    import storytelling
    try:
        max_sentence = ((contract or {}).get('script') or {}).get('max_sentence_words')
        storytelling.require_lint(episode.get('moments') or [], max_words=max_sentence)
        if content_type == 'explainer':
            value = storytelling.check_explainer(episode.get('moments') or [])
        else:
            selection_rules = (contract or {}).get('selection') or {}
            product_rules = selection_rules.get('product') or {}
            if product_rules.get('required'):
                import product as product_gate
                value = product_gate.audit(episode.get('moments') or [], contract)
                if not value['passed']:
                    raise ValueError('Product demonstration check failed: ' +
                                     ' | '.join(value['issues']))
            else:
                value = storytelling.check_claim_proof(episode.get('moments') or [])
                lesson_rules = selection_rules.get('lesson') or {}
                if int(lesson_rules.get('block_version') or 0) >= 2:
                    import lesson as lesson_gate
                    value = lesson_gate.audit(episode.get('moments') or [], contract)
                    if not value['passed']:
                        raise ValueError('Lesson/context check failed: ' + ' | '.join(value['issues']))
                else:
                    storytelling.check_lesson(episode.get('moments') or [])
        _check(rows, 'claim-proof-result', True,
               f'{content_type}: every item states a claim, shows proof and lands a result')
        if content_type == 'five_things':
            if ((contract or {}).get('selection') or {}).get('product', {}).get('required'):
                _check(rows, 'product', True,
                       'five_things: every item shows a different product doing the '
                       'claimed job, with the result and the honest price')
            else:
                _check(rows, 'lesson', True,
                       'five_things: every item teaches a different, non-obvious lesson '
                       'with the situation visible before the action')
    except ValueError as error:
        _check(rows, 'claim-proof-result', False, str(error))


def _manifest_observation_checks(moment, rows, keys=('visual_observation', 'payoff_observation')):
    name = moment.get('name') or str(moment.get('source'))
    missing = [key for key in keys if not str(moment.get(key) or '').strip()]
    if missing:
        _check(rows, f'observation:{name}', False,
               f'{name}: record actual {", ".join(missing)} from the footage')
    else:
        _check(rows, f'observation:{name}', True, f'{name}: the observed setup and payoff are recorded')


def review_clip(clip, source, *, contract=None, project=None, total=None, state=None,
                taken_events=None, stage='build'):
    """Critique one standalone clip against its source and current export."""
    rows = []
    label = clip.get('title') or clip.get('id') or 'clip'
    duration_check(total, contract, rows, label=label)
    plan = None
    if project and (Path(project) / 'edit-plan.json').is_file():
        plan = _read(Path(project) / 'edit-plan.json')
        if total is None:
            total = plan.get('duration')
        duration_check(total, contract, rows, label=label)
    plan_checks(plan, rows, continuous=bool(clip.get('native_only')))
    framing_checks(source, clip, rows, label=label)
    overlay_checks(source, clip, rows, label=label)
    event_checks([clip], rows, taken_events=taken_events)
    if not str(clip.get('visual_observation') or '').strip():
        _check(rows, 'observation', False,
               f'{label}: record what was actually observed in the source')
    else:
        _check(rows, 'observation', True, f'{label}: source observation is recorded')
    if project:
        export = Path(project) / 'short.mp4'
        if export.is_file():
            project_report(project, _digest(export), [1], rows, stage=stage)
        elif stage == 'review':
            _check(rows, 'export', False, f'{label}: short.mp4 is missing')
    return report(rows, stage=stage, subject=label)


def review_episode(episode, *, contract=None, project=None, total=None, state=None,
                   taken_events=None, stage='build'):
    """Critique a ranked or continuous episode as one edit."""
    rows = []
    label = episode.get('id') or 'episode'
    moments = episode.get('moments') or []
    expected = int(((contract or {}).get('selection') or {}).get('count') or 5)
    _check(rows, 'count', len(moments) == expected,
           f'{len(moments)} moments selected; the contract requires {expected}')
    sources = {source['id']: source for source in episode.get('sources') or []}
    plan = None
    if project and (Path(project) / 'edit-plan.json').is_file():
        plan = _read(Path(project) / 'edit-plan.json')
        if total is None:
            total = plan.get('duration')
    if total is None and moments:
        total = sum(float(moment.get('end') or 0) - float(moment.get('start') or 0)
                    for moment in moments) + 3.0
    continuous = episode.get('content_type') in ('five_things', 'explainer')
    duration_check(total, contract, rows, label=label)
    plan_checks(plan, rows, continuous=continuous)
    event_checks(moments, rows, taken_events=taken_events)
    for moment in moments:
        source = sources.get(moment.get('source'))
        if not source:
            _check(rows, f'source:{moment.get("name")}', False,
                   f'{moment.get("name") or moment.get("rank")}: source is not in this episode')
            continue
        framing_checks(source, moment, rows)
        overlay_checks(source, moment, rows)
        _manifest_observation_checks(moment, rows)
    _story_checks(episode, rows, contract)
    if project:
        export = Path(project) / 'short.mp4'
        if export.is_file():
            project_report(project, _digest(export), [1, 2, 3, 4, 5], rows, stage=stage)
        elif stage == 'review':
            _check(rows, 'export', False, f'{label}: short.mp4 is missing')
    return report(rows, stage=stage, subject=label)


def require(value, *, gate='critic', subject=None, root=None):
    """Raise unless every critic check passed, and record each failure first."""
    if value.get('passed'):
        return value
    recorded = []
    for failure in value.get('failures') or []:
        recorded.append(failures.log(gate, failure['id'], failure['detail'],
                                     subject=subject or value.get('subject'), root=root))
    detail = '; '.join(failure['detail'] for failure in value.get('failures') or [])
    repeated = [row for row in recorded if row.get('recurrence', 1) > 1]
    if repeated:
        detail += f' ({len(repeated)} recurring failure(s); change the inputs instead of retrying)'
    raise ValueError(f'Critic rejected {subject or value.get("subject")}: {detail}')


def report_path(project):
    return Path(project) / 'critic-report.json'
