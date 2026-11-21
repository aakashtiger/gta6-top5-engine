"""Load the user's own app credentials from an ignored file.

Expected shape (see top5/social-credentials.example.json):
  {"youtube": {"client_id": ..., "client_secret": ..., "refresh_token": ...},
   "instagram": {"access_token": ..., "ig_user_id": ..., "graph_version": "v23.0"}}

Values are never printed by the CLI and never written into receipts.
"""
import json
import os
from pathlib import Path

from workspace import ROOT

DEFAULT = ROOT / 'secrets' / 'social.json'
REQUIRED = {
    'youtube': ('client_id', 'client_secret', 'refresh_token'),
    'instagram': ('access_token', 'ig_user_id'),
}
OPTIONAL = {
    'youtube': ('channel_id',),
    'instagram': ('graph_version',),
}
HINT = ('Copy top5/social-credentials.example.json to secrets/social.json and fill in '
        'your own Google Cloud and Meta app credentials.')


def path():
    """Resolve the credentials path; GTA6_SOCIAL_CREDENTIALS overrides it."""
    return Path(os.environ.get('GTA6_SOCIAL_CREDENTIALS') or DEFAULT)


def load():
    source = path()
    if not source.is_file():
        raise ValueError(f'No social credentials at {source}. {HINT}')
    try:
        value = json.loads(source.read_text(encoding='utf-8-sig'))
    except json.JSONDecodeError as error:
        raise ValueError('Social credentials are not valid JSON: ' + str(error)) from None
    if not isinstance(value, dict):
        raise ValueError('Social credentials must be a JSON object keyed by platform')
    return value


def platform(name):
    if name not in REQUIRED:
        raise ValueError('Unknown credential platform: ' + name)
    block = load().get(name) or {}
    missing = [key for key in REQUIRED[name] if not block.get(key)]
    if missing:
        raise ValueError(f'{name} credentials are incomplete: missing {", ".join(missing)}. {HINT}')
    return block


def presence():
    """Report readiness without echoing secret values."""
    try:
        data = load()
    except ValueError as error:
        detail = str(error)
        return {name: {'ready': False, 'detail': detail} for name in REQUIRED}
    result = {}
    for name, fields in REQUIRED.items():
        block = data.get(name) or {}
        missing = [key for key in fields if not block.get(key)]
        result[name] = {'ready': not missing, 'missing': missing}
    return result
