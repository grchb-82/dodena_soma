"""Per-profile local secret webhooks and validated ingestion action."""
import json
from aiohttp import web
import voluptuous as vol
from homeassistant.components import webhook
from homeassistant.exceptions import HomeAssistantError
from .const import DOMAIN


def register_profile_webhook(hass, hub, profile_id, token):
    async def receive(_hass, _id, request):
        try:
            if request.content_length is not None and request.content_length > 16384:
                return web.Response(status=413)
            data = bytearray()
            async for chunk in request.content.iter_chunked(4096):
                data.extend(chunk)
                if len(data)>16384:
                    return web.Response(status=413)
            payload = json.loads(data)
            # Profile comes exclusively from the registered secret, never JSON.
            await hub.ingest_token(profile_id,token,payload)
        except (ValueError,TypeError,UnicodeDecodeError):
            return web.Response(status=400)
        except Exception:
            return web.Response(status=503)
        return web.Response(status=200,text='OK')
    webhook.async_register(hass,DOMAIN,'SOMA Tanita',token,receive,local_only=True,allowed_methods=['POST'])


def unregister_profile_webhook(hass, token):
    webhook.async_unregister(hass,token)


async def upload_body(runtime, target):
    return await runtime.sync.manual(target)


def register_services(hass):
    from .websocket import hub_for
    from .profiles import active_user
    from .database import LEGACY

    async def ingest(call):
        try:
            hub = hub_for(hass)
            async with hub.lock:
                profile = call.data.get('profile_id','')
                if not profile and len(hub.profiles)>1:
                    raise ValueError('Bei mehreren SOMA-Profilen ist profile_id erforderlich.')
                if call.context.user_id:
                    user = await hass.auth.async_get_user(call.context.user_id)
                    if not active_user(user):
                        raise ValueError('Zugriff nicht erlaubt.')
                    runtime = hub.resolve(user,profile)
                else:
                    # Only single-profile installations retain the old default.
                    # Explicit profile_id is mandatory for multi-profile calls.
                    runtime = hub.runtimes.get(profile or LEGACY)
                    if not runtime or hub.closed:
                        raise ValueError('SOMA-Profil nicht verfügbar.')
                await runtime.ingest(call.data['measurement'])
        except ValueError as exc:
            raise HomeAssistantError(str(exc)) from None
        except Exception:
            raise HomeAssistantError('SOMA ingestion failed') from None
    if not hass.services.has_service(DOMAIN,'ingest_tanita'):
        hass.services.async_register(DOMAIN,'ingest_tanita',ingest,schema=vol.Schema({
            vol.Required('measurement'):dict,vol.Optional('profile_id'):str}))
