"""Authenticated profile-scoped application API.

Every request resolves the current HA user and its permitted profile before
reading data or accepting actions. The frontend is not an authorization layer.
"""
import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.util import dt as dt_util

from .const import DOMAIN, VERSION
from .model_io import load
from .view import make_view
from .services import upload_body
from .profiles import AccessDenied, active_user, personal_setting
from . import database as db, maintenance


def hub_for(hass):
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state.value == 'loaded' and getattr(entry,'runtime_data',None):
            return entry.runtime_data
    raise ValueError('SOMA nicht verfügbar.')


async def request_user(hass, connection):
    connection_user = getattr(connection,'user',None)
    user = await hass.auth.async_get_user(connection_user.id) if connection_user else None
    if not active_user(user):
        raise AccessDenied('Zugriff nicht erlaubt.')
    return user


def authorize_action(user, action, key):
    """External connections, profile assignment and global migration are admin-only."""
    if user.is_admin:
        return
    if action in ('refresh','tanita','upload','sync_resolve','export'):
        return
    if action == 'setting' and personal_setting(key):
        return
    if action == 'script' and key in (
            'script.fitness_schlafnacht_speichern','script.fitness_recovery_morgen_speichern',
            'script.fitness_recovery_wachheit_speichern','script.fitness_recovery_tag_speichern',
            'script.fitness_recovery_vortag_bb_speichern','script.fitness_recovery_standardwerte'):
        return
    raise AccessDenied('Nur für Administratoren.')


@websocket_api.websocket_command({
    vol.Required('type'):DOMAIN+'/read',
    vol.Optional('view',default='allgemein'):str,
    vol.Optional('profile_id',default=''):str,
})
@websocket_api.async_response
async def read(hass,connection,msg):
    try:
        hub = hub_for(hass)
        async with hub.lock:
            user = await request_user(hass,connection)
            runtime = hub.resolve(user,msg['profile_id'])
            admin = user.is_admin
            is_settings = msg['view']=='settings'
            async with runtime.lock:
                if hub.conflicts(runtime):
                    runtime.source_conflict=True
                    runtime.last_success=None
                    runtime.values={}
                    runtime.calendar=[]
                view = await runtime.run(make_view,runtime,msg['view'],dt_util.now()) if not is_settings else None
                specs = {k:v for k,v in load('settings').items()
                         if k!='input_boolean.fitness_soma_publish' and (admin or personal_setting(k))}
                states = {k:{'state':s.state,'unit':s.attributes.get('unit_of_measurement','')}
                          for k,s in runtime.values.items()
                          if k in specs or k.startswith(('sensor.fitness_','input_number.tanita_'))
                          or k in load('sources') or k.endswith('_formatiert')}
                sync = await runtime.run(db.upload_summary,runtime.engine) if is_settings else {}
                result = {
                    'version':VERSION,'profile_id':runtime.profile_id,
                    'profiles':hub.public_profiles(user),'admin':admin,
                    'sync':sync,'calendar':runtime.calendar,'view':view,'states':states,
                    'settings':{k:runtime.settings[k] for k in specs},'specs':specs,
                    'last_success':runtime.last_success,'errors':runtime.errors,
                    'source_status':('conflict' if runtime.source_conflict else
                                     runtime.source_status if runtime.last_success else 'unavailable'),
                    'views':[{'title':v['title'],'path':v['path'],'icon':v['icon']} for v in load('dashboard')],
                }
                if admin and is_settings:
                    result.update(
                        sources=load('sources'),mapping=runtime.mapping,
                        activity_entry=runtime.activity_entry,
                        garmin_entries=[{'id':e.entry_id,'title':e.title} for e in hass.config_entries.async_entries('garmin_connect')],
                        yazio_entries=[{'id':e.entry_id,'title':e.title} for e in hass.config_entries.async_entries('yazio')],
                        webhook=hub.profiles[runtime.profile_id]['webhook_token'],
                        garmin_multi_upload=hub.garmin_multi_upload,
                        users=await hub.user_options())
        connection.send_result(msg['id'],result)
    except AccessDenied:
        connection.send_error(msg['id'],'unauthorized','Kein Zugriff auf dieses SOMA-Profil.')
    except Exception:
        connection.send_error(msg['id'],'soma_error','SOMA-Daten nicht verfügbar.')


async def _write(hub, user, runtime, action, key, value):
    authorize_action(user,action,key)
    if action in ('profile_create','profile_bind'):
        if not isinstance(value,dict) or set(value)!={'name','user_id'}:
            raise ValueError('Profilname und Benutzer erforderlich.')
        if action=='profile_create':
            return {'profile_id':await hub.create(value['name'],value['user_id'])}
        if key != runtime.profile_id:
            raise AccessDenied('Profil zuerst auswählen.')
        await hub.bind(runtime.profile_id,value['name'],value['user_id'])
        return {}
    if action in ('cleanup_preview','cleanup_apply'):
        async with runtime.lock:
            tz=dt_util.now().tzinfo
            if action=='cleanup_preview':
                return await runtime.run(maintenance.preview,runtime.engine,tz)
            if not isinstance(value,str) or len(value)!=64:
                raise ValueError('Gültige Bereinigungsvorschau erforderlich.')
            return await runtime.run(maintenance.apply,runtime.engine,tz,value)
    if action=='sync_resolve':
        if value not in ('confirm','retry','cancel'):
            raise ValueError('Ungültige Upload-Aktion.')
        return {'status':await runtime.sync.resolve(key,value)}
    if action=='setting':
        await runtime.configure(key,value)
    elif action=='source':
        await runtime.map_source(key,value)
    elif action=='activity_entry':
        await runtime.set_activity_entry(value)
    elif action=='refresh':
        await runtime.refresh()
    elif action=='import':
        await runtime.import_legacy()
    elif action=='script':
        await runtime.action(key)
    elif action=='tanita':
        await runtime.ingest(value)
    elif action=='upload':
        return {'status':await upload_body(runtime,key)}
    elif action=='export':
        if key not in ('night','day','body','model','extrema'):
            raise ValueError('Unbekannter Archivtyp.')
        return {'records':await runtime.run(db.records,runtime.engine,key,1000)}
    else:
        raise ValueError('Unbekannte Aktion.')
    return {}


@websocket_api.websocket_command({
    vol.Required('type'):DOMAIN+'/write',
    vol.Required('action'):str,
    vol.Required('profile_id'):str,
    vol.Optional('key',default=''):str,
    vol.Optional('value'):object,
})
@websocket_api.async_response
async def write(hass,connection,msg):
    try:
        hub = hub_for(hass)
        async with hub.lock:
            user = await request_user(hass,connection)
            if not msg['profile_id']:
                raise AccessDenied('Profil zuerst auswählen.')
            runtime = hub.resolve(user,msg['profile_id'])
            result = await _write(hub,user,runtime,msg['action'],msg['key'],msg.get('value'))
        connection.send_result(msg['id'],result)
    except AccessDenied:
        connection.send_error(msg['id'],'unauthorized','Kein Zugriff auf diese SOMA-Aktion.')
    except ValueError as exc:
        connection.send_error(msg['id'],'invalid',str(exc))
    except Exception:
        connection.send_error(msg['id'],'soma_error','Aktion fehlgeschlagen. Datenstatus vor Wiederholung prüfen.')


def register(hass):
    if not hass.data.get(DOMAIN+'_ws'):
        websocket_api.async_register_command(hass,read)
        websocket_api.async_register_command(hass,write)
        hass.data[DOMAIN+'_ws']=True
