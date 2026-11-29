"""What the Studio wizard may produce, and how a typed topic resolves.

The catalog is the single place that knows the difference between a category
(what kind of content), a format (how the video is researched and cut) and a
topic (what this episode is about). Formats come from the shared registry in
``app/formats.py``; a planned category is visible so the expansion path is real,
but it cannot be queued until its source adapter exists.
"""
import random as _random

import paths
import formats as registry

FORMATS = {row['id']: row for row in registry.formats()}

ALIASES = {
    'car crash': 'vehicle-crash', 'car crashes': 'vehicle-crash', 'vehicle crash': 'vehicle-crash',
    'crash': 'vehicle-crash', 'crashes': 'vehicle-crash', 'truck crash': 'vehicle-crash',
    'bike crash': 'bike-crash', 'motorcycle crash': 'bike-crash', 'bicycle': 'bike-crash',
    'plane crash': 'plane-crash', 'aeroplane crash': 'plane-crash', 'airplane crash': 'plane-crash',
    'helicopter crash': 'plane-crash', 'aircraft': 'plane-crash',
    'swim': 'swimming', 'swimming': 'swimming', 'water': 'swimming', 'diving': 'swimming',
    'police': 'police-chases', 'cops': 'police-chases', 'police chase': 'police-chases',
    'chase': 'escapes', 'escapes': 'escapes',
    'explosion': 'explosions', 'explosions': 'explosions', 'boom': 'explosions',
    'ragdoll': 'ragdolls', 'ragdolls': 'ragdolls', 'physics': 'physics',
    'npcs': 'npc-roasts', 'npc': 'npc-roasts', 'npc roast': 'npc-roasts',
    'realism': 'realism', 'details': 'hidden-details', 'hidden details': 'hidden-details',
    'animals': 'animals', 'pets': 'animals', 'flirting': 'flirting',
    'guns': 'gun-npc', 'gun': 'gun-npc', 'shooting': 'gun-npc',
    'crazy': 'crazy', 'random': 'random', 'surprise me': 'random', 'any': 'random',
}


def formats(category=None, available_only=False):
    """Every registered format, or one category's formats."""
    rows = []
    for fmt in registry.formats(category=category):
        if available_only and fmt['status'] != 'active':
            continue
        low, high = fmt['duration_seconds']
        rows.append({
            'id': fmt['id'],
            'label': fmt['label'],
            'content_type': fmt['content_type'],
            'seconds': f'{low:g}-{high:g}',
            'detail': fmt['summary'],
            'category': fmt['category'],
            'engine': fmt['engine'],
            'adapter': fmt['adapter'],
            'status': fmt['status'],
            'available': fmt['status'] == 'active',
            'blocked_reason': fmt.get('blocked_reason'),
            'aliases': fmt['aliases'],
        })
    return rows


def categories():
    """Category rows with their formats and topics attached for the wizard."""
    rows = []
    for category in registry.categories():
        rows.append({**category,
                     'formats': formats(category=category['id']),
                     'topics': topics(category=category['id'])})
    return rows


def format_for(ident):
    row = registry.get(ident)
    low, high = row['duration_seconds']
    return {
        'id': row['id'],
        'label': row['label'],
        'content_type': row['content_type'],
        'seconds': f'{low:g}-{high:g}',
        'detail': row['summary'],
        'category': row['category'],
        'engine': row['engine'],
        'adapter': row['adapter'],
        'status': row['status'],
        'available': row['status'] == 'active',
        'blocked_reason': row.get('blocked_reason'),
    }


def themes():
    return paths.settings().get('themes') or []


def _settings_topics():
    rows = []
    for theme in themes():
        rows.append({'id': theme['id'], 'label': theme.get('title') or theme['id'],
                     'content_type': theme.get('content_type', 'top5'),
                     'test': theme.get('test', ''), 'category': 'gaming'})
    rows.append({'id': 'random', 'label': 'Surprise me (rotates themes)',
                 'content_type': 'top5', 'test': 'Picks the least recently used theme.',
                 'category': 'gaming'})
    return rows


def topics(category='gaming'):
    """Topics for one category. Gaming keeps the existing settings themes."""
    category = category or 'gaming'
    row = registry.category_for(category)
    if row.get('topics_source') == 'settings':
        return _settings_topics()
    rows = [{**topic, 'category': category} for topic in row.get('topics') or []]
    rows.sort(key=lambda topic: topic['id'] == 'random')
    return rows


def resolve_topic(text, category='gaming'):
    """Map free text or an alias to a real topic id in this category."""
    value = str(text or '').strip()
    category = category or 'gaming'
    if not value:
        raise ValueError('Choose a topic, or "random"')
    key = value.lower().replace('-', ' ').replace('_', ' ')
    key = ' '.join(key.split())
    rows = topics(category)
    ids = {row['id'] for row in rows}
    if value.lower() in ids:
        return value.lower()
    if category == 'gaming':
        if key in ALIASES:
            return ALIASES[key]
        for theme in themes():
            if key == str(theme.get('title', '')).lower() or key in str(theme.get('title', '')).lower():
                return theme['id']
    for row in rows:
        if key in (str(row.get('label', '')).lower(), str(row.get('id', '')).lower()):
            return row['id']
        if key and key in str(row.get('label', '')).lower():
            return row['id']
    raise ValueError(f'Unknown topic for {category}: {value}. Pick one from the catalog or use random.')


def pick_theme(rng=None, recent=()):
    """Rotate to a theme that is not in the recent list when possible."""
    rng = rng or _random
    pool = [theme['id'] for theme in themes() if theme['id'] not in set(recent)]
    if not pool:
        pool = [theme['id'] for theme in themes()]
    if not pool:
        raise ValueError('settings.json has no themes')
    return rng.choice(sorted(pool))
