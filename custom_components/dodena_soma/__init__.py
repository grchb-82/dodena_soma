"""DODENA SOMA integration lifecycle."""
import logging
from homeassistant.const import Platform
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.event import async_track_time_change
from .const import DOMAIN
from .database import initialize,DatabaseSafetyError
from .model_io import preload, ModelResourceError
_LOGGER=logging.getLogger(__name__)
PLATFORMS=[Platform.SENSOR]
def _setup_functions():
    from .websocket import register
    from .services import register_services
    return register,register_services

def _entry_functions():
    from .runtime import Runtime
    from .panel import register_panel,remove_panel
    from .services import register_webhook,unregister_webhook
    return Runtime,register_panel,remove_panel,register_webhook,unregister_webhook

async def async_setup(hass,config):
    register,register_services=await hass.async_add_executor_job(_setup_functions)
    register(hass);register_services(hass);return True

async def async_setup_entry(hass,entry):
    Runtime,register_panel,remove_panel,register_webhook,unregister_webhook=await hass.async_add_executor_job(_entry_functions)
    try:
        sample_ids=await hass.async_add_executor_job(preload)
        engine=await hass.async_add_executor_job(initialize,entry.data)
    except ModelResourceError as exc:raise ConfigEntryNotReady(str(exc)) from None
    except DatabaseSafetyError as exc:raise ConfigEntryNotReady(str(exc)) from None
    except Exception:raise ConfigEntryNotReady('SOMA database unavailable') from None
    runtime=Runtime(hass,entry,engine,sample_ids);entry.runtime_data=runtime
    forwarded=False;panel=False
    try:
        await runtime.start()
        await hass.config_entries.async_forward_entry_setups(entry,PLATFORMS);forwarded=True
        await register_panel(hass);panel=True
        register_webhook(hass,entry)
        async def tick(_now):
            try:await runtime.refresh()
            except Exception:
                runtime.last_success=None
                from homeassistant.helpers.dispatcher import async_dispatcher_send
                from .runtime import SIGNAL
                async_dispatcher_send(hass,SIGNAL)
                _LOGGER.warning('SOMA update unavailable')
            try:
                await runtime.sync.process()
            except Exception:
                _LOGGER.warning('SOMA synchronization queue unavailable')
        entry.async_on_unload(async_track_time_change(hass,tick,minute=list(range(0,60,5)),second=0))
    except Exception as exc:
        _LOGGER.warning('SOMA initialization failed (%s)',type(exc).__name__)
        if panel:remove_panel(hass)
        if forwarded:await hass.config_entries.async_unload_platforms(entry,PLATFORMS)
        unregister_webhook(hass,entry);await runtime.close()
        raise ConfigEntryNotReady('SOMA initialization failed') from None
    return True
async def async_unload_entry(hass,entry):
    from .panel import remove_panel
    from .services import unregister_webhook
    if not await hass.config_entries.async_unload_platforms(entry,PLATFORMS):return False
    unregister_webhook(hass,entry);remove_panel(hass);await entry.runtime_data.close();return True
