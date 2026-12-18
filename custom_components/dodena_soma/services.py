"""Validated Tanita ingestion, local-only secret webhook and explicit external uploads."""
import secrets
import json
from aiohttp import web
import voluptuous as vol
from homeassistant.components import webhook
from homeassistant.exceptions import HomeAssistantError
from .const import DOMAIN

# Persisted random token in HA config entry; never derived from predictable entry ID.
def webhook_id(entry):return entry.data.get('webhook_id','')

def register_webhook(hass,entry):
    token=webhook_id(entry)
    if not token:
        token=secrets.token_urlsafe(32);hass.config_entries.async_update_entry(entry,data={**entry.data,'webhook_id':token})
    async def receive(_hass,_id,request):
        try:
            if request.content_length is not None and request.content_length>16384:return web.Response(status=413)
            data=bytearray()
            async for chunk in request.content.iter_chunked(4096):
                data.extend(chunk)
                if len(data)>16384:return web.Response(status=413)
            payload=json.loads(data);await entry.runtime_data.ingest(payload)
        except (ValueError,TypeError,UnicodeDecodeError):return web.Response(status=400)
        except Exception:return web.Response(status=503)
        return web.Response(status=200,text='OK')
    webhook.async_register(hass,DOMAIN,'SOMA Tanita',token,receive,local_only=True,allowed_methods=['POST'])

def unregister_webhook(hass,entry):
    if webhook_id(entry):webhook.async_unregister(hass,webhook_id(entry))

async def upload_body(runtime, target):
    return await runtime.sync.manual(target)

def register_services(hass):
    from .websocket import runtime
    async def ingest(call):
        if call.context.user_id:
            user=await hass.auth.async_get_user(call.context.user_id)
            if not user or not user.is_admin:raise HomeAssistantError('Admin required')
        try:await runtime(hass).ingest(call.data['measurement'])
        except ValueError as exc:raise HomeAssistantError(str(exc)) from None
        except Exception:raise HomeAssistantError('SOMA ingestion failed') from None
    if not hass.services.has_service(DOMAIN,'ingest_tanita'):
        hass.services.async_register(DOMAIN,'ingest_tanita',ingest,schema=vol.Schema({vol.Required('measurement'):dict}))
