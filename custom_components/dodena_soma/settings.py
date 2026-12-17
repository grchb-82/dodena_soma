"""Validate settings independently of Home Assistant and the frontend."""
import re
from datetime import date, datetime
from .model_io import load
from .model_engine import number
ENTITY=re.compile(r'^(sensor|input_number|input_select|input_boolean|input_datetime|calendar|script)\.[a-z0-9_]+$')

def defaults():return {k:v['default'] for k,v in load('settings').items()}

def validate(key,value):
    spec=load('settings').get(key)
    if not spec: raise ValueError('Unbekannter Parameter.')
    kind=spec['kind']
    if kind=='input_number':
        x=number(value)
        if x is None or not spec['min']<=x<=spec['max']:raise ValueError('Wert außerhalb des Bereichs.')
        return x
    if kind=='input_boolean':
        if not isinstance(value,bool):raise ValueError('Schalterwert erwartet.')
    elif kind=='input_select':
        if value not in spec['options']:raise ValueError('Ungültige Auswahl.')
    elif kind=='input_text':
        if not isinstance(value,str) or len(value)>spec.get('max',128):raise ValueError('Ungültiger Text.')
        if 'entitaet' in key or 'garmin_weight' in key:
            if value and not re.fullmatch(r'sensor\.[a-z0-9_]+',value):raise ValueError('Sensor-ID erwartet.')
    elif kind=='input_datetime':
        if not isinstance(value,str) or len(value)>40:raise ValueError('Ungültiges Datum.')
        if value:
            if spec['has_time']:datetime.fromisoformat(value)
            else:
                if date.fromisoformat(value)>=date.today():raise ValueError('Geburtsdatum muss in der Vergangenheit liegen.')
    return value

def check_windows(settings):
    get=lambda k:settings['input_number.fitness_recovery_'+k]
    if not get('min_naechte')<=get('referenz_tage')<=get('langzeit_tage'):raise ValueError('Mindestnächte ≤ Kurzzeit ≤ Langzeit erforderlich.')
