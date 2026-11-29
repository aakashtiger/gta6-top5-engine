"""The whole content system as one read-only view.

The registry knows the contracts, the ledger knows which of them are actually
enforced, and the gates know what evidence they demand. Keeping those three in
separate files is right for editing, but it hides the system from the person
using it. The Studio's System view and the static snapshot dashboard both read
this module, so the answer to "what does this format enforce?" is written once.

Nothing here mutates production state or invents evidence.
"""
from __future__ import annotations

import json
from pathlib import Path

import formats
import games
import lesson as lesson_gate
import product as product_gate
from workspace import ROOT

LEDGER = ROOT / 'top5' / 'rules-ledger.json'


def _read(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}


def _format_rows():
    rows = []
    for row in formats.formats():
        applies = formats.applicability(row)
        selection = row.get('selection') or {}
        rows.append({
            'id': row['id'],
            'label': row['label'],
            'category': row['category'],
            'status': row['status'],
            'engine': row['engine'],
            'archetype': row.get('archetype'),
            'summary': row['summary'],
            'duration_seconds': row.get('duration_seconds'),
            'narration': bool((row.get('script') or {}).get('narration')),
            'gates': list(row.get('gates') or []),
            'required_gates': applies['required_gates'],
            'advisory_checks': applies['advisory_checks'],
            'not_applicable': applies['not_applicable'],
            'lesson': selection.get('lesson') or {},
            'product': selection.get('product') or {},
            'payoff': (row.get('payoff') or {}).get('definition'),
            'blocked_reason': row.get('blocked_reason'),
        })
    return rows


def _applies_to(rows, key):
    return [row['id'] for row in rows if (row.get(key) or {}).get('required')]


def _gate_definitions(rows):
    return {
        'lesson': {
            'title': 'Teachable item',
            'module': 'app/lesson.py',
            'enforces': 'Every narrated item names a situation, a method, the wrong '
                        'default it corrects, the visible result and where else it applies.',
            'fields': list(lesson_gate.LESSON_FIELDS),
            'kinds': list(lesson_gate.LESSON_KINDS),
            'defaults': dict(lesson_gate.DEFAULTS),
            'context': ['starts_at', 'problem', 'onset', 'consequence', 'ends_at',
                        'observation'],
            'applies_to': _applies_to(rows, 'lesson'),
            'note': 'The cut must open on the situation, hold the setup, and keep the '
                    'result on screen; a clip that starts mid-action fails.',
        },
        'product': {
            'title': 'Demonstrated product',
            'module': 'app/product.py',
            'enforces': 'A product roundup shows the product doing the claimed job, the '
                        'result, the price actually seen, and an honest verdict.',
            'fields': list(product_gate.FIELDS) + ['price_seen'],
            'defaults': dict(product_gate.DEFAULTS),
            'context': ['starts_at', 'problem', 'onset', 'consequence', 'ends_at',
                        'observation'],
            'applies_to': _applies_to(rows, 'product'),
            'note': 'The product must be on screen before use; a clip that opens with '
                    'the job half done cannot show what changed.',
        },
        'script': {
            'title': 'Narrative lint',
            'module': 'app/storytelling.py',
            'enforces': 'Narrated formats never say "and then"; formats that set '
                        'script.max_sentence_words also cap sentence length.',
            'applies_to': [row['id'] for row in rows if row['narration']],
            'note': 'Product packs set their own cap or none, because a demo line is '
                    'not a lesson line.',
        },
    }


PIPELINE = [
    {'stage': 'Category', 'detail': 'What kind of content; owns topics and the source adapter.'},
    {'stage': 'Format', 'detail': 'How it is researched, scripted, framed and paid off.'},
    {'stage': 'Discovery', 'detail': 'Platforms, window, rank key and required evidence.'},
    {'stage': 'Selection', 'detail': 'Distinct events, one cut each, setup before action.'},
    {'stage': 'Script', 'detail': 'Narration shape and lint, or a silent native cut.'},
    {'stage': 'Gates', 'detail': 'Lesson/product, happening, payoff, framing and critic.'},
    {'stage': 'Review', 'detail': 'Frames, audio and transcript are checked before export.'},
    {'stage': 'Export', 'detail': 'A reviewed file; publishing still needs a confirmed slot.'},
]


def snapshot():
    categories = formats.categories()
    rows = _format_rows()
    ledger = _read(LEDGER)
    counts = ledger.get('counts') or {}
    game_rows = [{
        'id': row['id'],
        'label': row.get('label') or row['id'],
        'publisher': row.get('publisher'),
        'aliases': row['aliases'],
        'legacy': [str(name) for name in row.get('legacy') or []],
        'related': [str(name) for name in row.get('related') or []],
    } for row in games.rows()]
    return {
        'summary': {
            'categories': len(categories),
            'active_categories': sum(1 for row in categories if row['available']),
            'formats': len(rows),
            'active_formats': sum(1 for row in rows if row['status'] == 'active'),
            'planned_formats': sum(1 for row in rows if row['status'] == 'planned'),
            'narrated_formats': sum(1 for row in rows if row['narration']),
            'gates': len({gate for row in rows for gate in row['required_gates']}),
            'enforced_rules': counts.get('enforced', 0),
            'advisory_rules': counts.get('advisory', 0),
            'unstated_rules': counts.get('unstated_in_code', 0),
            'conflicting_rules': counts.get('conflicting', 0),
        },
        'categories': [{
            'id': row['id'],
            'label': row['label'],
            'state': row['state'],
            'summary': row['summary'],
            'adapter': row.get('adapter'),
            'format_count': row['format_count'],
            'active_formats': row['active_formats'],
            'available': row['available'],
        } for row in categories],
        'formats': rows,
        'gates': _gate_definitions(rows),
        'games': game_rows,
        'pipeline': PIPELINE,
        'ledger': {
            'version': ledger.get('version'),
            'updated': ledger.get('updated'),
            'counts': counts,
            'rules': ledger.get('rules') or [],
        },
    }
