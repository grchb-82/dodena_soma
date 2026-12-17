"""Load immutable bundled model definitions and their human-readable formulas."""
from pathlib import Path
import json
from functools import lru_cache

ROOT = Path(__file__).parent / 'models'

def resolve(value):
    if isinstance(value, dict):
        if set(value) == {'$template'}:
            return (ROOT / 'templates' / value['$template']).read_text(encoding='utf-8').rstrip('\n')
        return {key: resolve(item) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve(item) for item in value]
    return value

@lru_cache(maxsize=None)
def load(name):
    return resolve(json.loads((ROOT / (name + '.json')).read_text(encoding='utf-8')))
