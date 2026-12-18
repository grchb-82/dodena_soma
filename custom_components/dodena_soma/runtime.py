"""Orchestration, archival and source mapping. All database/model work runs off-loop."""
import asyncio
import logging
from datetime import timedelta, timezone
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util
from . import database as db, body
from .const import DOMAIN, VERSION
from .model_engine import State, ModelEngine, number
from .model_io import load
from .settings import defaults, validate, check_windows, ENTITY
from .sources import normalize, formatted
from .sampling import changes
from .maintenance import initialize_boundary
from .synchronization import DeliveryQueue

_LOGGER=logging.getLogger(__name__)
SIGNAL=DOMAIN+'_update'
ARCHIVES={'night':'sensor.fitness_schlafarchiv','day':'sensor.fitness_recovery_tagesarchiv'}
EXTREMA=('sensor.fitness_bb_tagesminimum','sensor.fitness_bb_tagesmaximum')

class Runtime:
    def __init__(self,hass,entry,engine,sample_ids):
        self.hass=hass;self.entry=entry;self.engine=engine;self.lock=asyncio.Lock();self.model=ModelEngine();self.values={};self.settings=defaults();self.mapping={};self.errors=[];self.last_success=None;self.closed=False;self.calendar=[];self.activity_ids=[]
        self.sample_ids=sample_ids
        self.sync=DeliveryQueue(self)

    async def run(self,fn,*args):return await self.hass.async_add_executor_job(fn,*args)

    async def start(self):
        await self.run(initialize_boundary,self.engine)
        data=await self.run(db.read_settings,self.engine)
        self.settings.update(data.get('settings',{}));self.mapping=data.get('mapping',{});self.activity_entry=data.get('activity_entry','')
        await self.refresh()

    def collect(self):
        registry=er.async_get(self.hass)
        entries=self.hass.config_entries.async_entries('garmin_connect')
        selected=self.activity_entry or (entries[0].entry_id if len(entries)==1 else '')
        garmin_ids=[e.entity_id for e in er.async_entries_for_config_entry(registry,selected) if e.domain=='sensor'] if selected else []
        values={}
        sources=set(load('sources'))|set(garmin_ids)|{v for k,v in self.settings.items() if isinstance(v,str) and v.startswith('sensor.')}
        for logical in sources:
            actual=self.mapping.get(logical,logical);s=self.hass.states.get(actual)
            if s:
                values[logical]=normalize(logical,State(s.state,dict(s.attributes),s.last_updated,getattr(s,'last_reported',s.last_updated)),actual==logical)
        formatted(values)
        for k,v in self.settings.items():
            spec=load('settings')[k];values[k]=State('on' if v is True else 'off' if v is False else v,{'unit_of_measurement':spec.get('unit_of_measurement','')})
        for k in ('fitness_recovery_v4_initialisiert','fitness_recovery_v3_initialisiert'):values['input_boolean.'+k]=State('on')
        return values,garmin_ids

    def calculate(self,values,garmin_ids,now,night_trigger,day_trigger,event):
        old={}
        for kind,key in ARCHIVES.items():
            rows=[p for _,p in db.records(self.engine,kind,91)]
            old[kind]={r[0]:r for r in rows}
            values[key]=State(rows[-1][0] if rows else 'leer',{'rows':rows})
        ext=db.records(self.engine,'extrema',1)
        if ext and ext[-1][0]==now.date().isoformat():
            for k,v in ext[-1][1].items():values[k]=State(v,{'datum':ext[-1][0]})
        measurements=db.records(self.engine,'body',1);body.apply(values,measurements[-1][1] if measurements else None)
        ctx=self.model.evaluate(values,now,garmin_ids,night_trigger,day_trigger,event)
        if 'sensor.fitness_recovery_tagesarchiv' not in values:values[ARCHIVES['day']]=State('leer',{'rows':[]})
        rows=[]
        for kind,key in ARCHIVES.items():
            for row in values.get(key,State()).attributes.get('rows',[]):
                if old[kind].get(row[0])!=row:rows.append((kind,row[0],row))
        extrema={k:number(values.get(k,State()).state) for k in EXTREMA}
        if not ext or ext[-1]!=(now.date().isoformat(),extrema):
            rows.append(('extrema',now.date().isoformat(),extrema))
        # Save immutable raw archives and current model version/results; no age-based deletion.
        for key in ('sensor.fitness_garmin_kalibrierung','sensor.fitness_garmin_vergleich','sensor.fitness_recovery_auswertung','sensor.fitness_bb_modell'):
            payload=values.get(key,State()).attributes
            if payload:
                record_key=now.date().isoformat()+':'+key
                record={'version':'V5.6/'+VERSION,'result':payload}
                if db.get_record(self.engine,'model',record_key)!=record:
                    rows.append(('model',record_key,record))
        db.write_records(self.engine,rows)
        previous=db.latest_samples(self.engine)
        sample={}
        for k in self.sample_ids:
            if not (k.startswith('sensor.') or k.startswith('input_number.tanita_')):
                continue
            if measurements and k.startswith('input_number.tanita_'):
                continue  # raw body history is read at its original timestamp
            state=values.get(k,State())
            v=number(state.state)
            if v is not None or k in previous:
                sample[k]=(v,str(state.attributes.get('unit_of_measurement') or '')[:32])
        db.write_sparse_samples(self.engine,changes(now,previous,sample))
        return values,ctx,list(self.model.errors)

    async def refresh(self,night_trigger='automatic',day_trigger=None,event=None):
        async with self.lock:
            if self.closed:return
            return await self.refresh_locked(night_trigger,day_trigger,event)

    async def refresh_locked(self,night_trigger='automatic',day_trigger=None,event=None):
        now=dt_util.now();values,garmin_ids=self.collect()
        if day_trigger is None:
            if now.hour==23 and now.minute>=45:day_trigger='automatic'
            elif now.hour>=10 and now.minute in range(10,20):day_trigger='yesterday_auto'
        self.values,self.ctx,self.errors=await self.run(self.calculate,values,garmin_ids,now,night_trigger,day_trigger,event)
        self.last_success=now.isoformat();self.activity_ids=garmin_ids
        await self.refresh_calendar(now)
        async_dispatcher_send(self.hass,SIGNAL)
        return self.errors

    async def refresh_calendar(self,now):
        key='calendar.garmin_connect_geplante_trainings'
        entity=self.mapping.get(key,key)
        self.calendar=[]
        if not self.hass.states.get(entity) or not self.hass.services.has_service('calendar','get_events'):
            return
        try:
            result=await self.hass.services.async_call('calendar','get_events',
                {'start_date_time':now.isoformat(),'end_date_time':(now+timedelta(days=7)).isoformat()},
                target={'entity_id':entity},blocking=True,return_response=True)
            self.calendar=[{'start':str(e.get('start','')),'summary':str(e.get('summary',''))} for e in result.get(entity,{}).get('events',[])[:100]]
        except Exception:
            self.calendar=[]

    async def save(self):await self.run(db.save_settings,self.engine,{'settings':self.settings,'mapping':self.mapping,'activity_entry':self.activity_entry})

    async def configure(self,key,value):
        async with self.lock:
            new={**self.settings,key:validate(key,value)};check_windows(new)
            self.sync.validate_settings(new,self.settings)
            await self.run(db.save_settings,self.engine,{'settings':new,'mapping':self.mapping,'activity_entry':self.activity_entry});self.settings=new
            await self.refresh_locked('startup')

    async def map_source(self,key,value):
        if key not in load('sources') or not ENTITY.fullmatch(value) or key.split('.')[0]!=value.split('.')[0]:raise ValueError('Ungültige Quellenzuordnung.')
        async with self.lock:
            new={**self.mapping,key:value};await self.run(db.save_settings,self.engine,{'settings':self.settings,'mapping':new,'activity_entry':self.activity_entry});self.mapping=new
            await self.refresh_locked('startup')

    async def set_activity_entry(self,entry_id):
        if entry_id and entry_id not in {e.entry_id for e in self.hass.config_entries.async_entries('garmin_connect')}:raise ValueError('Garmin-Konto nicht gefunden.')
        async with self.lock:
            await self.run(db.save_settings,self.engine,{'settings':self.settings,'mapping':self.mapping,'activity_entry':entry_id});self.activity_entry=entry_id
            await self.refresh_locked('startup')

    async def ingest(self,data):
        item=body.validate(data,dt_util.now())
        async with self.lock:
            if self.closed:raise ValueError('SOMA wird beendet.')
            await self.run(db.store_measurement,self.engine,item,self.sync.jobs_for(item))
            # The measurement and jobs are already committed. A failed
            # display refresh must not cause the sender to repeat ingestion.
            try:
                await self.refresh_locked('startup')
            except Exception:
                self.last_success=None
                _LOGGER.warning('SOMA measurement stored; display refresh unavailable')
        return item['Date']

    async def import_legacy(self):
        now=dt_util.now();items=[]
        for kind,key in ARCHIVES.items():
            s=self.hass.states.get(key)
            for row in (s.attributes.get('rows',[]) if s else []):
                if not isinstance(row,(list,tuple)) or len(row) not in ((23,24) if kind=='night' else (14,)):continue
                try:
                    from datetime import date
                    day=date.fromisoformat(row[0]);
                    if day>now.date():continue
                    if kind=='night' and (any(number(x) is None for x in row[1:5]) or not 1<=number(row[1])<=1440):continue
                    if any(x is not None and number(x) is None for x in (row[1:] if kind=='night' else row[1:-1]) if x is not None):continue
                    r=[row[0]]+[number(x) if x is not None else None for x in (row[1:] if kind=='night' else row[1:-1])]
                    if kind=='night' and len(r)==23:r.append(None)
                    if kind=='day':
                        if row[-1] not in ('snapshot','garmin_vortag',None):continue
                        r.append(row[-1])
                    if kind=='night' and (any(x<0 for x in r[2:5]) or sum(r[2:5])>r[1]+2):continue
                    items.append((kind,row[0],r))
                except (ValueError,TypeError,AssertionError):continue
        async with self.lock:
            new=dict(self.settings)
            for key in load('settings'):
                if key.startswith(('input_number.','input_boolean.','input_datetime.','input_text.','input_select.')) and 'soma_' not in key and 'profil_referenz' not in key:
                    s=self.hass.states.get(key)
                    if s:
                        try:new[key]=validate(key,s.state=='on' if key.startswith('input_boolean.') else s.state)
                        except ValueError:pass
            check_windows(new)
            await self.run(db.write_records,self.engine,items,False)
            await self.run(db.save_settings,self.engine,{'settings':new,'mapping':self.mapping,'activity_entry':self.activity_entry});self.settings=new
            await self.refresh_locked('startup')
        return len(items)

    async def action(self,name):
        if name=='script.fitness_schlafnacht_speichern':
            async with self.lock:
                await self.refresh_locked('manual')
                if not self.model.action_valid.get(1):raise ValueError('Keine gültige Nacht gespeichert.')
        elif name in ('script.fitness_recovery_morgen_speichern','script.fitness_recovery_wachheit_speichern'):
            kind='morgen' if 'morgen' in name else 'wachheit'
            if self.values.get(ARCHIVES['night'],State()).state!=dt_util.now().date().isoformat():raise ValueError('Zuerst heutige Nacht archivieren.')
            await self.refresh('feedback',event={'kind':kind,'value':int(self.settings['input_number.fitness_recovery_'+kind])})
        elif name=='script.fitness_recovery_tag_speichern':
            async with self.lock:
                await self.refresh_locked('startup','manual')
                if not self.model.action_valid.get(5):raise ValueError('Keine gültigen Tagesdaten.')
        elif name=='script.fitness_recovery_vortag_bb_speichern':
            async with self.lock:
                await self.refresh_locked('startup','yesterday_manual')
                if not self.model.action_valid.get(5):raise ValueError('Vortagesdaten fehlen oder sind ungültig.')
        elif name=='script.fitness_recovery_standardwerte':
            async with self.lock:
                keys=[k for k in defaults() if any(x in k for x in ('referenz_tage','langzeit_tage','min_naechte','gewicht_','recovery_morgen','recovery_wachheit'))]
                new={**self.settings,**{k:defaults()[k] for k in keys}}
                await self.run(db.save_settings,self.engine,{'settings':new,'mapping':self.mapping,'activity_entry':self.activity_entry});self.settings=new;await self.refresh_locked('startup')
        elif name=='script.waage_sync':
            source=self.mapping.get(name,name)
            if not self.hass.services.has_service('script',source.split('.')[1]):raise ValueError('Vorhandenes Waagen-Skript nicht verfügbar.')
            await self.hass.services.async_call('script',source.split('.')[1],{},blocking=True);await self.refresh('startup')
        else:raise ValueError('Unbekannte Aktion.')

    async def close(self):
        async with self.lock:self.closed=True;await self.run(self.engine.dispose)

