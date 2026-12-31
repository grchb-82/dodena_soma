"""Persistent Tanita delivery queue. Only known pre-dispatch failures retry.

A cloud action can succeed remotely and still raise locally. Persist 'sending'
before calling it; after a crash or exception, require explicit reconciliation.
"""
from datetime import datetime, timedelta, timezone
from homeassistant.helpers import entity_registry as er
from . import database as db, body

TARGETS = ('garmin', 'yazio')
MAX_ATTEMPTS = 8


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def flag(target):
    return 'input_boolean.fitness_soma_auto_' + target


def target_setting(target):
    return ('input_text.fitness_soma_garmin_weight' if target == 'garmin'
            else 'input_text.fitness_soma_yazio_entry')


class DeliveryQueue:
    def __init__(self, runtime):
        self.runtime = runtime

    @property
    def hass(self):
        return self.runtime.hass

    def destination(self, target, settings):
        """Freeze destination identity; never fall back to another account."""
        if self.runtime.hub.conflicts(self.runtime,settings=settings):
            raise ValueError('Datenquellenkonflikt.')
        value = settings[target_setting(target)]
        domain = 'garmin_connect' if target == 'garmin' else 'yazio'
        entries = self.hass.config_entries.async_entries(domain)
        if target == 'garmin':
            # Older provider versions ignored or rejected entity_id. Only
            # use multi-account routing with the documented 3.0.3+ series.
            rec = er.async_get(self.hass).async_get(value)
            state = self.hass.states.get(value)
            if (not rec or rec.platform != domain or not state
                    or state.attributes.get('device_class') != 'weight'
                    or rec.config_entry_id not in {e.entry_id for e in entries}):
                raise ValueError('Gewichts-Entität eines Garmin-Kontos erforderlich.')
            if len(entries)>1 and not self.runtime.hub.garmin_multi_upload:
                raise ValueError('Garmin-Mehrkontenversand erfordert eine unterstützte Version ab 3.0.3.')
            return {'entity':value,'account':rec.config_entry_id}
        if value not in {e.entry_id for e in entries}:
            raise ValueError('YAZIO-Konto auswählen.')
        # No verified multi-account write contract was available for YAZIO.
        if len(entries)>1:
            raise ValueError('YAZIO-Mehrkontenversand ist noch nicht freigegeben.')
        return {'account':value}

    def validate_settings(self, settings, old=None):
        for target in TARGETS:
            if settings[flag(target)] and (old is None or
                    settings[flag(target)] != old[flag(target)] or
                    settings[target_setting(target)] != old[target_setting(target)]):
                self.destination(target, settings)

    def jobs_for(self, item):
        jobs=[]
        for target in TARGETS:
            if not self.runtime.settings[flag(target)]:
                continue
            try:
                dest=self.destination(target,self.runtime.settings)
                job=self.new_job(dest)
            except ValueError:
                job=self.new_job(None)
                job.update(status='review',reason='destination_unavailable')
            jobs.append(('upload',target+':'+item['Date'],job))
        return jobs

    @staticmethod
    def new_job(dest):
        now=utc_now()
        return {'status':'pending','destination':dest,'attempts':0,
                'next_attempt':now,'updated':now,'reason':''}

    async def save(self,key,job):
        job['updated']=utc_now()
        await self.runtime.run(db.write_records,self.runtime.engine,[('upload',key,job)])

    async def defer(self,key,job,reason):
        attempts=job.get('attempts',0)+1
        job.update(attempts=attempts,reason=reason,
                   status='failed' if attempts>=MAX_ATTEMPTS else 'pending',
                   next_attempt=(datetime.now(timezone.utc)+
                                 timedelta(minutes=min(60,5*2**(attempts-1)))).isoformat())
        await self.save(key,job)

    async def deliver(self,key,job):
        """Caller holds runtime.lock. No implicit retarget or ambiguous retry."""
        target,stamp=key.split(':',1)
        if job.get('status')!='pending' or target not in TARGETS:
            return
        try:
            dest=self.destination(target,self.runtime.settings)
        except ValueError:
            await self.defer(key,job,'destination_unavailable')
            return
        if dest!=job.get('destination'):
            job.update(status='review',reason='destination_changed')
            await self.save(key,job)
            return
        item=await self.runtime.run(db.get_record,self.runtime.engine,'body',stamp)
        if item is None:
            job.update(status='review',reason='measurement_missing')
            await self.save(key,job)
            return
        if target=='garmin':
            domain,service='garmin_connect','add_body_composition'
            data={body.GARMIN_FIELDS[k]:v for k,v in item.items() if k in body.GARMIN_FIELDS}
            data.update(timestamp=item['Date'],entity_id=dest['entity'])
        else:
            domain,service='yazio','add_weight'
            data={'weight':item['Weight'],'when':item['Date'],'config_entry_id':dest['account']}
        if not self.hass.services.has_service(domain,service):
            await self.defer(key,job,'service_unavailable')
            return
        job.update(status='sending',reason='',attempts=job.get('attempts',0)+1)
        await self.save(key,job)
        # Entity registration or provider entry state may have changed while
        # the sending marker was persisted. Recheck before any external call.
        try:
            if self.destination(target,self.runtime.settings)!=dest:
                raise ValueError('Destination changed')
        except ValueError:
            job.update(status='review',reason='destination_changed')
            await self.save(key,job)
            return
        try:
            await self.hass.services.async_call(domain,service,data,blocking=True)
        except Exception:
            job.update(status='review',reason='delivery_uncertain')
            await self.save(key,job)
            return
        job.update(status='submitted',reason='')
        await self.save(key,job)

    async def process(self):
        r=self.runtime
        async with r.lock:
            if r.closed:
                return
            for target in TARGETS:
                if not r.settings[flag(target)]:
                    continue
                jobs=await r.run(db.due_uploads,r.engine,target,utc_now())
                for key,job in jobs:
                    await self.deliver(key,job)

    async def manual(self,target):
        if target not in TARGETS:
            raise ValueError('Unbekanntes Upload-Ziel.')
        r=self.runtime
        async with r.lock:
            if r.closed:raise ValueError('SOMA wird beendet.')
            rows=await r.run(db.records,r.engine,'body',1)
            if not rows:
                raise ValueError('Keine gespeicherte Tanita-Messung.')
            key=target+':'+rows[-1][0]
            job=await r.run(db.get_record,r.engine,'upload',key)
            if job is not None:
                raise ValueError('Messung bereits in der Upload-Liste. Dort Status prüfen.')
            job=self.new_job(self.destination(target,r.settings))
            await self.save(key,job)
            await self.deliver(key,job)
            return job['status']

    async def resolve(self,key,action):
        r=self.runtime
        if not isinstance(key,str) or len(key)>128 or ':' not in key:
            raise ValueError('Ungültiger Auftrag.')
        target,stamp=key.split(':',1)
        if target not in TARGETS:
            raise ValueError('Unbekanntes Upload-Ziel.')
        async with r.lock:
            if r.closed:raise ValueError('SOMA wird beendet.')
            job=await r.run(db.get_record,r.engine,'upload',key)
            if not job or job.get('status') not in ('pending','failed','review','sending','attempted'):
                raise ValueError('Auftrag nicht bearbeitbar.')
            if action=='confirm':
                if job['status'] not in ('review','sending','attempted'):
                    raise ValueError('Nur unklare Übertragungen bestätigen.')
                job.update(status='confirmed',reason='verified_by_user')
                await self.save(key,job)
            elif action=='retry':
                if not await r.run(db.get_record,r.engine,'body',stamp):
                    raise ValueError('Messung fehlt.')
                dest=self.destination(target,r.settings)
                if job.get('destination') and job['destination']!=dest:
                    raise ValueError('Ursprüngliches Ziel stimmt nicht mit der aktuellen Auswahl überein.')
                job=self.new_job(dest)
                await self.save(key,job)
                await self.deliver(key,job)
            elif action=='cancel':
                job.update(status='cancelled',reason='cancelled_by_user')
                await self.save(key,job)
            else:
                raise ValueError('Unbekannte Aktion.')
            return job['status']
