"""Tanita input contract and derived body values."""
from datetime import datetime, timezone
from .model_engine import number, State, as_datetime
FIELDS = {
    'Weight': ('gewicht','kg',0.05,200), 'BodyFat': ('koerperfett','%',0,100),
    'BodyWater': ('koerperwasser','%',0,100), 'BoneMass': ('knochenmasse','kg',0,10),
    'MuscleMass': ('muskelmasse','kg',0,200), 'BMI': ('bmi','kg/m²',0,100),
    'VisceralFat': ('viszeral_fett','',1,59), 'MetabolicAge': ('metabolisches_alter','J.',12,90),
    'PhysiqueRating': ('koerpertyp','',1,9), 'BasalMetabolism': ('grundumsatz','kcal',0,10000),
}
GARMIN_FIELDS = {'Weight':'weight','BodyFat':'percent_fat','BodyWater':'percent_hydration','BoneMass':'bone_mass','MuscleMass':'muscle_mass','BMI':'bmi','VisceralFat':'visceral_fat_rating','MetabolicAge':'metabolic_age','PhysiqueRating':'physique_rating','BasalMetabolism':'basal_met'}

def validate(data, now):
    if not isinstance(data,dict) or set(data)-({'Date'}|FIELDS.keys()): raise ValueError('Unbekannte Tanita-Felder.')
    dt=as_datetime(data.get('Date'))
    if dt is None or dt.tzinfo is None or dt>now: raise ValueError('Messdatum mit Zeitzone erforderlich; nicht in der Zukunft.')
    result={'Date':dt.astimezone(timezone.utc).isoformat()}
    for k,(_,_,lo,hi) in FIELDS.items():
        if data.get(k) is None: continue
        x=number(data[k]);
        if x is None or not lo<=x<=hi or (k in ('PhysiqueRating','MetabolicAge') and x!=int(x)): raise ValueError(f'Ungültiger Messwert: {k}')
        result[k]=int(x) if k in ('PhysiqueRating','MetabolicAge') else x
    if 'Weight' not in result: raise ValueError('Gewicht fehlt.')
    for k in ('MuscleMass','BoneMass'):
        if result.get(k,0)>result['Weight']: raise ValueError('Körperkomponente größer als Gewicht.')
    return result

def apply(values, measurement):
    if measurement:
        for key,(suffix,unit,_,_) in FIELDS.items():
            # Never mix missing fields from an older measurement with new data.
            values['input_number.tanita_'+suffix]=State(measurement.get(key),{'unit_of_measurement':unit})
        if 'PhysiqueRating' in measurement:
            n=measurement['PhysiqueRating']; values['input_select.fitness_profil_tanita_koerpertyp']=State(f'{n} – Tanita')
    get=lambda e:number(values.get(e,State()).state)
    w=get('input_number.tanita_gewicht'); f=get('input_number.tanita_koerperfett'); m=get('input_number.tanita_muskelmasse'); b=get('input_number.tanita_knochenmasse')
    fat=w*f/100 if w is not None and w>0 and f is not None and 0<=f<=100 else None
    for name,val,unit in [('fettmasse',fat,'kg'),('fettfreie_masse',w-fat if fat is not None else None,'kg'),('muskelmasse',m,'kg'),('knochenmasse',b,'kg'),('muskelanteil',m/w*100 if m is not None and w and w>0 else None,'%')]:
        values['sensor.fitness_'+name]=State(round(val,2) if val is not None else None,{'unit_of_measurement':unit})
