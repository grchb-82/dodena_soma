"""Normalize units only when the source explicitly declares a compatible unit."""
from .model_engine import number,State
DURATIONS={'total_sleep_duration','garmin_connect_deep_sleep','garmin_connect_light_sleep','garmin_connect_rem_sleep','garmin_connect_awake_time','garmin_connect_unmeasurable_sleep','garmin_connect_sleep_need','active_time','sedentary_time','vigorous_intensity','activity_stress_duration','stress_duration','rest_stress_duration','uncat_stress_duration'}
FACTORS={'min':1,'minutes':1,'minute':1,'s':1/60,'sec':1/60,'seconds':1/60,'h':60,'hours':60,'hour':60}
FORMATTED={'gesamtschlafdauer_formatiert':'total_sleep_duration','tiefschlaf_formatiert':'garmin_connect_deep_sleep','leichtschlaf_formatiert':'garmin_connect_light_sleep','rem_schlaf_formatiert':'garmin_connect_rem_sleep'}

def normalize(logical,state,original=True):
    suffix=logical.split('.',1)[1];unit=str(state.attributes.get('unit_of_measurement') or '').strip().lower()
    target=None;factors={}
    if suffix in DURATIONS:target='min';factors=FACTORS
    elif suffix=='total_distance_mtr':target='m';factors={'m':1,'km':1000,'mi':1609.344}
    elif suffix in ('tanita_gewicht','tanita_muskelmasse','tanita_knochenmasse'):target='kg';factors={'kg':1,'g':.001,'lb':.45359237,'lbs':.45359237}
    elif suffix in ('tanita_koerperfett','tanita_koerperwasser'):target='%';factors={'%':1}
    if target is None:return state
    n=number(state.state)
    if n is None:return state
    if unit not in factors and (unit or not original):return State('unavailable',{'unit_of_measurement':target})
    return State(n*factors.get(unit,1),{**state.attributes,'unit_of_measurement':target},state.last_updated,state.last_reported)

def formatted(values):
    for key,source in FORMATTED.items():
        n=number(values.get('sensor.'+source,State()).state)
        if n is not None and n>=0:
            mins=round(n);values['sensor.'+key]=State(f'{mins//60}:{mins%60:02d} h')
