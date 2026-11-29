"""Editorial lint around the production gates, never in place of them.

The two reference repos are a research/script/packaging layer. Our moat is the
production layer: source provenance, payoff audit, framing, render/audio checks,
review gates and publish receipts. These modules sit around that moat:

* ``outliers``  ranks an idea against its own creator's median;
* ``pacing``    estimates a spoken script's beats and flags the weak ones;
* ``hooks``     scores a spoken hook and says what to look at again;
* ``packaging`` checks the visible caption window, hashtags, title and disclosure;
* ``metrics``   defines the post-publish vocabulary and refuses to fill gaps.

None of them may fail a build on its own. ``review_episode`` writes an advisory
report; a format may opt into pacing enforcement explicitly.
"""
from __future__ import annotations

import re

from . import hooks, metrics, outliers, packaging, pacing

__all__ = ['hooks', 'metrics', 'outliers', 'packaging', 'pacing', 'review_episode']


def _opening_line(episode):
    content = episode.get('content_type')
    if content == 'five_things':
        row = episode.get('listicle') or {}
        return row.get('opening_line') or 'In GTA 6, five things, no spoilers.'
    if content == 'explainer':
        row = episode.get('explainer') or {}
        return row.get('opening_line') or 'Here is how GTA 6 money actually works, in five steps.'
    title = str(episode.get('title') or 'crazy')
    topic = re.sub(r'^GTA\s*6\s*', '', title, flags=re.I)
    topic = re.sub(r'\s*MOMENTS?$', '', topic, flags=re.I).strip().lower() or 'crazy'
    return f'Top 5 GTA 6 {topic} moments.'


def _caption_intro(episode):
    if episode.get('caption_hook'):
        return episode['caption_hook']
    if episode.get('content_type') == 'five_things':
        return (episode.get('listicle') or {}).get('opening_line') or _opening_line(episode)
    if episode.get('content_type') == 'explainer':
        return (episode.get('explainer') or {}).get('opening_line') or _opening_line(episode)
    return 'Top 5 ' + str(episode.get('title') or '').title() + '.'


def review_episode(episode, contract=None, samples=None):
    """Advisory script/packaging report for one episode manifest.

    ``contract`` is the resolved format contract. When a format has
    ``script.narration: false`` the script checks are reported as not applicable
    instead of failing a video that never had narration.
    """
    if contract is None:
        import formats
        contract = formats.contract_for_episode(episode)
    if contract is None:
        return {'available': False,
                'reason': 'No format contract matches this episode content_type; '
                          'add the episode format before relying on editorial lint.'}
    applicability = contract.get('applicability') or {}
    script = contract.get('script') or {}
    packaging_rules = contract.get('packaging') or {}
    moments = episode.get('moments') or []
    lines = []
    if applicability.get('narration'):
        lines.append({'text': _opening_line(episode), 'role': 'hook'})
        for moment in moments:
            if moment.get('narration'):
                lines.append({'text': moment['narration'], 'role': 'item'})
    script_report = None
    hook_report = {'skipped': 'this format has no spoken hook'}
    if applicability.get('narration'):
        script_report = pacing.lint(
            lines,
            words_per_second=script.get('words_per_second', 3.0),
            hook_max_seconds=script.get('hook_max_seconds', 3.0),
            target_seconds=contract.get('duration_seconds'))
    if applicability.get('hook'):
        hook_report = hooks.score_hook(_opening_line(episode), target_words=12)
    title_report = packaging.lint_title(
        episode.get('title', ''),
        max_chars=packaging_rules.get('title_max_chars', 60))
    caption_report = packaging.lint_caption(
        _caption_intro(episode),
        preview_chars=packaging_rules.get('caption_preview_chars', 125),
        hashtags=packaging_rules.get('hashtags', 3),
        disclosure_required=bool(packaging_rules.get('disclosure')))
    finding_count = len((script_report or {}).get('findings') or [])
    finding_count += len(title_report.get('findings') or []) + len(caption_report.get('findings') or [])
    return {
        'available': True,
        'format': contract['id'],
        'category': contract['category'],
        'narration': applicability.get('narration'),
        'applicability': applicability,
        'pacing': script_report or {'skipped': 'no narration in this format'},
        'hook': hook_report,
        'title': title_report,
        'caption': caption_report,
        'finding_count': finding_count,
        'advisory': True,
        'note': 'Advisory only. Source, payoff, framing, render and review gates remain the decision.',
    }


def review_packaging(episode, caption_text, contract, title=None):
    """Package the caption/title checks for the moment a build writes captions."""
    rules = contract.get('packaging') or {}
    return {
        'format': contract['id'],
        'title': packaging.lint_title(title or episode.get('title', ''),
                                      max_chars=rules.get('title_max_chars', 60)),
        'caption': packaging.lint_caption(caption_text,
                                          preview_chars=rules.get('caption_preview_chars', 125),
                                          hashtags=rules.get('hashtags', 3),
                                          disclosure_required=bool(rules.get('disclosure'))),
        'advisory': True,
    }
