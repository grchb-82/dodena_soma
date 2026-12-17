"""Local execution of the versioned Fitness V5.6 formula definitions.

The state facade mirrors only the HA template operations used by the original
package. It does not expose HA service calls or arbitrary user templates.
"""
import ast
import json
import math
from datetime import datetime, date, timedelta, timezone
from statistics import median
from types import SimpleNamespace
from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment
from .model_io import load

MISSING = ('unknown', 'unavailable', '', None)

def number(value, default=None):
    try:
        if isinstance(value, bool): return default
        x = float(value)
        return x if math.isfinite(x) else default
    except (ValueError, TypeError, OverflowError): return default

def as_datetime(value, default=None):
    try:
        if isinstance(value, datetime): return value
        if isinstance(value, date): return datetime.combine(value, datetime.min.time())
        if isinstance(value, (float,int)): return datetime.fromtimestamp(value, timezone.utc)
        return datetime.fromisoformat(str(value).replace('Z','+00:00'))
    except (ValueError, TypeError, OverflowError, OSError): return default

class State:
    def __init__(self, value='unknown', attributes=None, stamp=None, reported=None):
        self.state = str(value) if value is not None else 'unknown'
        self.attributes = attributes or {}
        self.last_updated = stamp or datetime(1970,1,1,tzinfo=timezone.utc)
        self.last_reported = reported or self.last_updated

class States:
    def __init__(self, values): self.values = values
    def __call__(self, key): return self[key].state
    def __getitem__(self, key): return self.values.get(key, State())

class ModelEngine:
    def __init__(self):
        self.env = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)
        self.env.filters.update(median=median, from_json=json.loads, to_json=json.dumps,
                                float=number, int=lambda v,default=0: int(number(v)) if number(v) is not None else default)
        self.cache = {}
        self.errors = []
        self.action_valid = {}

    def context(self, values, now, garmin_ids=()):
        states = States(values)
        def timestamp(v, default=None):
            x = as_datetime(v)
            if x is None: return default
            try: return (x if x.tzinfo else x.replace(tzinfo=now.tzinfo)).timestamp()
            except (ValueError, OverflowError, OSError): return default
        self.env.filters['timestamp_custom'] = lambda v,fmt,local=True: datetime.fromtimestamp(v, now.tzinfo if local else timezone.utc).strftime(fmt)
        return dict(states=states, state_attr=lambda e,a: states[e].attributes.get(a),
                    has_value=lambda e: states(e) not in MISSING, is_state=lambda e,v: states(e)==v,
                    is_number=lambda v: number(v) is not None, now=lambda:now,
                    timedelta=timedelta, as_datetime=as_datetime, as_timestamp=timestamp,
                    as_local=lambda d: d.astimezone(now.tzinfo), integration_entities=lambda _:garmin_ids)

    def render(self, source, ctx, raw=False):
        if not isinstance(source,str): return source
        if source not in self.cache: self.cache[source]=self.env.from_string(source)
        result=self.cache[source].render(ctx).strip()
        if raw: return result
        try: return ast.literal_eval(result)
        except (ValueError,SyntaxError): return result

    def group(self, index, values, ctx, trigger='startup', event=None):
        group=load(f'group_{index:02}')
        local=dict(ctx, trigger=SimpleNamespace(id=trigger,event=SimpleNamespace(data=event or {})))
        try:
            for action in group.get('actions',[]):
                for key,source in action.get('variables',{}).items():
                    local[key]=self.render(source,local)
        except Exception as exc:
            self.errors.append(f'group {index}: {type(exc).__name__}')
            return
        if 'valid' in local:self.action_valid[index]=local['valid'] is True
        for spec in group['sensor']:
            key=spec['default_entity_id']; local['this']=values.get(key,State())
            try:
                if 'availability' in spec and not self.render(spec['availability'],local):
                    values[key]=State('unavailable');continue
                value=self.render(spec['state'],local)
                attrs={k:self.render(v,local) for k,v in spec.get('attributes',{}).items()}
                if spec.get('unit_of_measurement'): attrs['unit_of_measurement']=spec['unit_of_measurement']
                if key=='sensor.fitness_profil_alter': attrs['quelle']='Geburtsdatum' if number(value) is not None else 'Geburtsdatum fehlt oder ungültig'
                values[key]=State(value,attrs)
            except Exception as exc:
                self.errors.append(f'{key}: {type(exc).__name__}')
                if index not in (1,5,13): values[key]=State('unavailable')

    def evaluate(self, values, now, garmin_ids=(), night_trigger='startup', day_trigger=None, event=None):
        self.errors=[]
        self.action_valid={}
        ctx=self.context(values,now,garmin_ids)
        for i in (10,11,15,1,0,2,3,4,7,8,9,12,13,5,6,14):
            if i==5 and day_trigger is None: continue
            self.group(i,values,ctx, night_trigger if i==1 else day_trigger if i==5 else 'startup',event)
        return ctx
