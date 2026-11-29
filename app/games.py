"""Game registry: which game a gaming episode is about, and what proves it.

The validator used to hardcode GTA 6 in three places: legacy-footage rejection,
frame-level verification, and the spoken opening line. That made a single game
the definition of the whole system. A game is data now:

    {"id": "GTA6", "aliases": [...], "legacy": [...], "related": [...]}

`canonical()` resolves a name a user typed ("gta 6", "GTA VI") to the registry id.
`accepts()` decides whether a recorded `game_verification.game` names this game.
`legacy_pattern()` builds the regex that catches the older titles which must not
stand in for the current one.

Nothing here looks at pixels. The evidence string is still a human observation;
this module only makes sure it is attached to the right game.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / 'formats' / 'games.json'


def _read():
    try:
        data = json.loads(PATH.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as error:
        raise ValueError(f'Cannot read the game registry: {error}') from None
    if not isinstance(data, dict):
        raise ValueError('The game registry must be a JSON object')
    return data


def rows():
    data = _read()
    out = []
    for row in data.get('games') or []:
        name = str(row.get('id') or '').strip()
        if not name:
            raise ValueError('A game needs an id')
        out.append({**row, 'id': name,
                    'aliases': [str(a) for a in row.get('aliases') or []]})
    return out


def default():
    data = _read()
    return str(data.get('default') or (rows()[0]['id'] if rows() else 'GTA6'))


def get(ident):
    key = ' '.join(str(ident or '').split()).lower()
    if not key:
        key = default().lower()
    for row in rows():
        names = [row['id']] + row['aliases']
        if key in {str(name).strip().lower() for name in names}:
            return row
    raise ValueError('Unknown game: ' + str(ident) + '. Choose ' +
                     ', '.join(row['id'] for row in rows()))


def canonical(ident=None):
    return get(ident)['id']


def accepts(ident, recorded):
    """Whether a recorded verification game names the expected game."""
    if not recorded:
        return False
    try:
        return get(recorded)['id'] == get(ident)['id']
    except ValueError:
        return False


def legacy_pattern(ident=None):
    """A regex matching older titles that must not stand in for this game."""
    row = get(ident)
    titles = [title for title in row.get('legacy') or [] if str(title).strip()]
    if not titles:
        return None
    ordered = sorted({str(title) for title in titles}, key=len, reverse=True)
    return re.compile(r'\b(?:' + '|'.join(re.escape(t) for t in ordered) + r')\b', re.I)


def label(ident=None):
    return get(ident)['label']
