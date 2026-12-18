"""Load bundled models once, outside the HA event loop."""
from pathlib import Path
import json
from functools import lru_cache

ROOT = Path(__file__).parent / 'models'
GROUPS = tuple(f'group_{i:02}' for i in range(16))
RESOURCES = ('settings', 'sources', 'dashboard', *GROUPS)


class ModelResourceError(ValueError):
    """The installation is incomplete or contains invalid resources."""


def _decode(value):
    """Join bundled source lines without altering formula whitespace."""
    if isinstance(value, dict):
        if '$template' in value:
            raise ValueError('Unresolved legacy template reference')
        if set(value) == {'$lines'}:
            lines = value['$lines']
            if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
                raise ValueError('Invalid template source')
            return '\n'.join(lines)
        return {key: _decode(child) for key, child in value.items()}
    if isinstance(value, list):
        return [_decode(child) for child in value]
    return value


@lru_cache(maxsize=None)
def load(name):
    if name not in RESOURCES:
        raise ModelResourceError('Unknown model resource')
    try:
        value = _decode(json.loads((ROOT / (name + '.json')).read_text(encoding='utf-8')))
        if name in GROUPS:
            if not isinstance(value['sensor'], list) or not value['sensor']:
                raise ValueError('Empty sensor group')
            for sensor in value['sensor']:
                if not isinstance(sensor['state'], str) or not sensor['default_entity_id']:
                    raise ValueError('Invalid sensor definition')
        elif not isinstance(value, dict if name == 'settings' else list) or not value:
            raise ValueError('Invalid resource')
        return value
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ModelResourceError(f'SOMA resource invalid or missing: models/{name}.json') from exc


def preload():
    """Called in the executor before creating runtime or forwarding platforms."""
    for name in RESOURCES:
        load(name)
    for name in ('panel-v011.js', 'ui.js', 'style.js'):
        if not (ROOT.parent / 'frontend' / name).is_file():
            raise ModelResourceError(f'SOMA resource missing: frontend/{name}')
    ids = [s['default_entity_id'] for name in GROUPS for s in load(name)['sensor']]
    if len(ids) != 55 or len(set(ids)) != len(ids):
        raise ModelResourceError('SOMA sensor definitions incomplete or duplicated')
    return frozenset(load('sources')) | frozenset(ids) | {
        'sensor.fitness_' + name
        for name in ('fettmasse', 'fettfreie_masse', 'muskelmasse', 'knochenmasse', 'muskelanteil')
    }
