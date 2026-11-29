"""Content-format contracts: which rules apply to which kind of video.

The pipeline was built around GTA 6 Top 5 episodes, then grew a listicle and a
standalone cut. Expanding to kitchen finds, news or garden hacks by cloning the
Top 5 validator would bake the wrong assumptions into every new category: not
every format needs a stream, not every script is narration, and not every payoff
is a crash.

This module is the single registry. A category owns its adapter and topics; a
format owns the discovery mode, selection rubric, script requirements, framing,
payoff definition, packaging and gates. `applicability()` states which gates are
required and which are advisory, so a silent native clip is not failed for
missing a script it never had.

Definitions live in ``formats/*.json``. Adding a category is data, not a renderer
change. Nothing here publishes, renders or invents evidence.
"""
from __future__ import annotations

import json
from pathlib import Path

from workspace import ROOT

FORMATS_DIR = ROOT / 'formats'
ARCHETYPES_PATH = FORMATS_DIR / 'archetypes.json'
STATUSES = ('active', 'planned')
ENGINES = ('top5', 'single', 'listicle', 'product_listicle', 'news_explainer',
           'explainer', 'howto')

# Content types that predate the registry still resolve to a real contract, so an
# older episode is never refused for lacking a `format` field.
CONTENT_TYPE_FORMATS = {
    'top5': 'gaming-top5',
    'five_things': 'gaming-listicle',
    'explainer': 'gaming-explainer',
    'single_best': 'gaming-standalone',
    'single_clip_batch': 'gaming-standalone',
}

# Gates that only make sense when there is a spoken script.
TEXT_GATES = {'story_peak', 'five_things_story', 'claim_proof_result', 'lesson_gate',
              'explainer_story', 'narration_action_sync', 'narration', 'pacing', 'hook'}


def _read(path):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as error:
        raise ValueError(f'Cannot read format definition {Path(path).name}: {error}') from None
    if not isinstance(data, dict):
        raise ValueError(f'Format definition {Path(path).name} must be a JSON object')
    return data


def _deep_merge(base, override):
    """Archetype defaults with the category pack's fields on top.

    Dicts merge, lists replace. A pack must be able to say "these five gates,
    not the archetype's six", so list replacement is deliberate.
    """
    if isinstance(base, dict) and isinstance(override, dict):
        merged = dict(base)
        for key, value in override.items():
            merged[key] = _deep_merge(base.get(key), value)
        return merged
    return override


def archetypes():
    """The reusable video shapes, by id."""
    data = _read(ARCHETYPES_PATH) if ARCHETYPES_PATH.is_file() else {'archetypes': []}
    rows = {}
    for row in data.get('archetypes') or []:
        name = str(row.get('id') or '').strip().lower()
        if not name:
            raise ValueError('An archetype needs an id')
        rows[name] = {**row, 'id': name}
    return rows


def _number_pair(value, field, name):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(f'{name}: {field} must be [low, high]')
    low, high = float(value[0]), float(value[1])
    if low > high:
        raise ValueError(f'{name}: {field} low is greater than high')
    return [low, high]


def _validate_category(row):
    name = str(row.get('id') or '').strip().lower()
    if not name:
        raise ValueError('A category needs an id')
    if row.get('state', 'planned') not in STATUSES:
        raise ValueError(f'{name}: state must be one of {", ".join(STATUSES)}')
    return {**row, 'id': name}


def _validate_format(row, categories):
    name = str(row.get('id') or '').strip().lower()
    if not name:
        raise ValueError('A format needs an id')
    if row.get('category') not in categories:
        raise ValueError(f'{name}: unknown category {row.get("category")!r}')
    if row.get('status') not in STATUSES:
        raise ValueError(f'{name}: status must be one of {", ".join(STATUSES)}')
    if row['status'] == 'active' and row.get('engine') not in ENGINES:
        raise ValueError(f'{name}: active format needs a known engine')
    if row['status'] == 'planned' and not row.get('blocked_reason'):
        raise ValueError(f'{name}: a planned format must state blocked_reason')
    discovery = row.get('discovery') or {}
    _number_pair(discovery.get('window_hours'), 'window_hours', name)
    if not discovery.get('platforms'):
        raise ValueError(f'{name}: discovery needs at least one platform')
    if not discovery.get('required_evidence'):
        raise ValueError(f'{name}: discovery needs required_evidence')
    _number_pair(row.get('duration_seconds'), 'duration_seconds', name)
    selection = row.get('selection') or {}
    if int(selection.get('count') or 0) < 1:
        raise ValueError(f'{name}: selection.count must be at least 1')
    script = row.get('script') or {}
    if not isinstance(script.get('narration'), bool):
        raise ValueError(f'{name}: script.narration must be true or false')
    if script['narration']:
        if float(script.get('words_per_second') or 0) <= 0:
            raise ValueError(f'{name}: narrated formats need words_per_second')
        if not script.get('structure'):
            raise ValueError(f'{name}: narrated formats need a script structure')
    if not (row.get('payoff') or {}).get('definition'):
        raise ValueError(f'{name}: payoff needs a definition')
    if not row.get('gates'):
        raise ValueError(f'{name}: list the gates that apply')
    return {**row, 'id': name, 'aliases': [str(a).lower() for a in row.get('aliases') or []]}


def load():
    """Read and validate the registry on every call; it is small and editable."""
    categories = [_validate_category(row) for row in _read(FORMATS_DIR / 'categories.json').get('categories') or []]
    by_id = {row['id']: row for row in categories}
    if len(by_id) != len(categories):
        raise ValueError('Category ids must be unique')
    shapes = archetypes()
    formats = []
    for path in sorted(FORMATS_DIR.glob('*.json')):
        if path.name in ('categories.json', 'archetypes.json', 'games.json'):
            continue
        raw = _read(path)
        parent = str(raw.get('extends') or '').strip().lower()
        if parent:
            if parent not in shapes:
                raise ValueError(f'{path.name}: unknown archetype {parent!r}')
            raw = _deep_merge(shapes[parent], raw)
            raw['archetype'] = parent
        row = _validate_format(raw, by_id)
        row['_file'] = path.name
        formats.append(row)
    ids = [row['id'] for row in formats]
    if len(set(ids)) != len(ids):
        raise ValueError('Format ids must be unique')
    formats.sort(key=lambda row: (int(row.get('order') or 100), row['id']))
    aliases = {}
    for row in formats:
        for alias in row['aliases']:
            if alias in aliases:
                raise ValueError(f'Alias {alias!r} is used by two formats')
            aliases[alias] = row['id']
    return {'categories': categories, 'formats': formats, 'aliases': aliases}


def categories():
    """Category rows with the formats that actually exist under them."""
    data = load()
    rows = []
    for category in data['categories']:
        owned = [row for row in data['formats'] if row['category'] == category['id']]
        rows.append({
            **category,
            'format_count': len(owned),
            'active_formats': [row['id'] for row in owned if row['status'] == 'active'],
            'available': any(row['status'] == 'active' for row in owned),
        })
    return rows


def category_for(ident):
    key = str(ident or '').strip().lower()
    for row in categories():
        if row['id'] == key:
            return row
    raise ValueError('Unknown category: ' + str(ident))


def formats(category=None, status=None):
    data = load()
    rows = list(data['formats'])
    if category:
        rows = [row for row in rows if row['category'] == category]
    if status:
        rows = [row for row in rows if row['status'] == status]
    return rows


def get(ident):
    key = str(ident or '').strip().lower()
    data = load()
    for row in data['formats']:
        if row['id'] == key or key in row['aliases']:
            return row
    raise ValueError('Unknown format: ' + str(ident) + '. Choose ' +
                     ', '.join(row['id'] for row in data['formats']))


def format_for(ident):
    return get(ident)


def applicability(fmt):
    """State which gates are required and which are advisory for this format.

    A format with ``script.narration: false`` has no script, no hook and no story
    gate. Its source, media, framing and consequence rules still apply. This is
    the explicit answer to "does this rule even belong to this video?".
    """
    script = fmt.get('script') or {}
    narration = bool(script.get('narration'))
    story = narration and bool(script.get('story_gate'))
    gates = [gate for gate in fmt.get('gates') or []
             if narration or gate not in TEXT_GATES]
    advisory = ['packaging']
    skipped = []
    if narration:
        advisory.append('pacing')
        if script.get('hook_lint'):
            advisory.append('hook')
    else:
        skipped.extend(['narration', 'story', 'pacing', 'hook'])
    return {
        'narration': narration,
        'story': story,
        'pacing': narration,
        'hook': narration and bool(script.get('hook_lint')),
        'packaging': True,
        'required_gates': gates,
        'advisory_checks': advisory,
        'not_applicable': skipped,
        'pacing_enforced': bool(script.get('pacing_enforce')),
    }


def contract(ident):
    """The full, additive contract an episode or job must satisfy."""
    fmt = get(ident)
    data = load()
    category = next(row for row in data['categories'] if row['id'] == fmt['category'])
    return {
        'id': fmt['id'],
        'aliases': fmt['aliases'],
        'category': fmt['category'],
        'category_label': category['label'],
        'label': fmt['label'],
        'engine': fmt['engine'],
        'archetype': fmt.get('archetype'),
        'adapter': fmt['adapter'],
        'status': fmt['status'],
        'content_type': fmt['content_type'],
        'summary': fmt['summary'],
        'blocked_reason': fmt.get('blocked_reason'),
        'discovery': fmt['discovery'],
        'selection': fmt['selection'],
        'script': fmt['script'],
        'framing': fmt['framing'],
        'payoff': fmt['payoff'],
        'duration_seconds': fmt['duration_seconds'],
        'packaging': fmt['packaging'],
        'gates': fmt['gates'],
        'applicability': applicability(fmt),
    }


def contract_for_episode(episode):
    """Resolve an episode to its contract without breaking older manifests."""
    ident = episode.get('format')
    if not ident:
        ident = CONTENT_TYPE_FORMATS.get(episode.get('content_type'))
    if not ident:
        return None
    try:
        return contract(ident)
    except ValueError:
        return None


SETTINGS_PATH = ROOT / 'top5' / 'settings.json'


def _settings_topics():
    """Gaming keeps its richer themes in settings.json; read them without a cycle."""
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return []
    rows = []
    for theme in data.get('themes') or []:
        name = str(theme.get('id') or '').strip()
        if not name:
            continue
        rows.append({'id': name,
                     'label': str(theme.get('title') or name),
                     'test': str(theme.get('test') or ''),
                     'source': 'settings'})
    return rows


def topics(category):
    """Topics a category owns. Gaming keeps its existing settings themes."""
    row = category_for(category)
    if category == 'gaming':
        return _settings_topics()
    return list(row.get('topics') or [])


def summary_lines():
    """Compact text for the CLI brief."""
    lines = []
    for category in categories():
        owning = [row for row in formats(category=category['id'])]
        state = 'active' if category['available'] else 'planned'
        lines.append(f'{category["label"]} ({state}): ' +
                     ', '.join(f'{row["label"]} [{row["status"]}]' for row in owning))
    return lines


def tree():
    """Category -> active/planned formats, for the chooser in the CLI."""
    rows = []
    for category in categories():
        owning = [row for row in formats(category=category['id'])]
        rows.append({
            'id': category['id'],
            'label': category['label'],
            'state': category['state'],
            'summary': category['summary'],
            'adapter': category['adapter'],
            'topics': topic_rows(category['id']),
            'formats': [{
                'id': row['id'],
                'label': row['label'],
                'status': row['status'],
                'engine': row['engine'],
                'archetype': row.get('archetype'),
                'summary': row['summary'],
                'duration_seconds': row['duration_seconds'],
                'blocked_reason': row.get('blocked_reason'),
            } for row in owning],
            'available': any(row['status'] == 'active' for row in owning),
        })
    return rows


def topic_rows(category):
    """Topics a category owns, gaming from settings, the rest from the registry."""
    rows = []
    try:
        category_for(category)
    except ValueError:
        return rows
    if category == 'gaming':
        return _settings_topics()
    for topic in topics(category):
        rows.append({
            'id': str(topic.get('id')),
            'label': str(topic.get('label') or topic.get('id')),
            'test': str(topic.get('test') or ''),
            'source': topic.get('source') or 'registry',
        })
    return rows


def choose(category=None, format_id=None):
    """The format a request resolves to, with a useful refusal otherwise."""
    if format_id:
        return get(format_id)
    if not category:
        active = [row for row in formats(status='active')]
        raise ValueError('Choose a category or a format. Active: ' +
                         ', '.join(row['id'] for row in active))
    category_for(category)
    rows = formats(category=category)
    active = [row for row in rows if row['status'] == 'active']
    if len(active) == 1:
        return active[0]
    if not active:
        planned = ', '.join(f'{row["id"]} ({row.get("blocked_reason")})' for row in rows)
        raise ValueError(f'No active format in {category}. Registered: {planned or "none"}')
    raise ValueError(f'Choose a format in {category}: ' +
                     ', '.join(row['id'] for row in active))
