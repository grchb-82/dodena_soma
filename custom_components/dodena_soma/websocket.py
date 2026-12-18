"""All private application reads/writes require an authenticated HA admin."""
import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.util import dt as dt_util
from .const import DOMAIN,VERSION
from .model_io import load
from .view import make_view
from .services import upload_body,webhook_id
from . import database as db, maintenance


def runtime(hass):
    for e in hass.config_entries.async_entries(DOMAIN):
        if e.state.value=='loaded' and getattr(e,'runtime_data',None):return e.runtime_data
    raise ValueError('SOMA nicht verfügbar.')

@websocket_api.websocket_command({vol.Required('type'):DOMAIN+'/read',vol.Optional('view',default='allgemein'):str})
@websocket_api.require_admin
@websocket_api.async_response
async def read(hass,connection,msg):
    try:
        r=runtime(hass)
        async with r.lock:
            view=await r.run(make_view,r,msg['view'],dt_util.now()) if msg['view']!='settings' else None
            states={k:{'state':s.state,'unit':s.attributes.get('unit_of_measurement','')} for k,s in r.values.items() if k in r.settings or k.startswith(('sensor.fitness_','input_number.tanita_')) or k in load('sources') or k.endswith('_formatiert')}
            sync=await r.run(db.upload_summary,r.engine) if msg['view']=='settings' else {}
            # Never include arbitrary sensor attributes or credentials in panel responses.
            result={'version':VERSION,'sync':sync,'calendar':r.calendar,'view':view,'states':states,'settings':r.settings,'specs':load('settings'),'sources':load('sources'),'mapping':r.mapping,'last_success':r.last_success,'errors':r.errors,'activity_entry':r.activity_entry,'garmin_entries':[{'id':e.entry_id,'title':e.title} for e in hass.config_entries.async_entries('garmin_connect')],'yazio_entries':[{'id':e.entry_id,'title':e.title} for e in hass.config_entries.async_entries('yazio')],'webhook':webhook_id(r.entry),'views':[{'title':v['title'],'path':v['path'],'icon':v['icon']} for v in load('dashboard')]}
        connection.send_result(msg['id'],result)
    except Exception:connection.send_error(msg['id'],'soma_error','SOMA-Daten nicht verfügbar.')

@websocket_api.websocket_command({vol.Required('type'):DOMAIN+'/write',vol.Required('action'):str,vol.Optional('key',default=''):str,vol.Optional('value'):object})
@websocket_api.require_admin
@websocket_api.async_response
async def write(hass,connection,msg):
    try:
        r=runtime(hass);action=msg['action'];key=msg['key'];value=msg.get('value')
        if action in ('cleanup_preview','cleanup_apply'):
            async with r.lock:
                tz=dt_util.now().tzinfo
                if action=='cleanup_preview':
                    result=await r.run(maintenance.preview,r.engine,tz)
                else:
                    if not isinstance(value,str) or len(value)!=64:
                        raise ValueError('Gültige Bereinigungsvorschau erforderlich.')
                    result=await r.run(maintenance.apply,r.engine,tz,value)
            connection.send_result(msg['id'],result);return
        if action=='sync_resolve':
            if value not in ('confirm','retry','cancel'):
                raise ValueError('Ungültige Upload-Aktion.')
            result=await r.sync.resolve(key,value)
            connection.send_result(msg['id'],{'status':result});return
        if action=='setting':await r.configure(key,value)
        elif action=='source':await r.map_source(key,value)
        elif action=='activity_entry':await r.set_activity_entry(value)
        elif action=='refresh':await r.refresh()
        elif action=='import':await r.import_legacy()
        elif action=='script':await r.action(key)
        elif action=='tanita':await r.ingest(value)
        elif action=='upload':
            status=await upload_body(r,key)
            connection.send_result(msg['id'],{'status':status});return
        elif action=='export':
            # Bounded page export; request older records via DB backup, not public endpoint.
            if key not in ('night','day','body','model','extrema'):raise ValueError('Unbekannter Archivtyp.')
            result=await r.run(db.records,r.engine,key,1000);connection.send_result(msg['id'],{'records':result});return
        else:raise ValueError('Unbekannte Aktion.')
        connection.send_result(msg['id'],{})
    except ValueError as exc:connection.send_error(msg['id'],'invalid',str(exc))
    except Exception:connection.send_error(msg['id'],'soma_error','Aktion fehlgeschlagen. Datenstatus vor Wiederholung prüfen.')

def register(hass):
    if not hass.data.get(DOMAIN+'_ws'):
        websocket_api.async_register_command(hass,read);websocket_api.async_register_command(hass,write);hass.data[DOMAIN+'_ws']=True
