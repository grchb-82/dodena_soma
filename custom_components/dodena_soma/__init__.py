"""DODENA SOMA integration lifecycle."""
import logging
from homeassistant.const import Platform
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.event import async_track_time_change
from .const import DOMAIN
from .database import initialize, DatabaseSafetyError
from .model_io import preload, ModelResourceError

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SENSOR]


def _setup_functions():
    from .websocket import register
    from .services import register_services
    return register, register_services


def _entry_functions():
    from .profiles import ProfileHub
    from .panel import register_panel, remove_panel
    return ProfileHub, register_panel, remove_panel


async def async_setup(hass, config):
    register, register_services = await hass.async_add_executor_job(_setup_functions)
    register(hass)
    register_services(hass)
    return True


async def async_setup_entry(hass, entry):
    ProfileHub, register_panel, remove_panel = await hass.async_add_executor_job(_entry_functions)
    try:
        sample_ids = await hass.async_add_executor_job(preload)
        engine = await hass.async_add_executor_job(initialize, entry.data)
    except (ModelResourceError, DatabaseSafetyError) as exc:
        raise ConfigEntryNotReady(str(exc)) from None
    except Exception:
        raise ConfigEntryNotReady('SOMA database unavailable') from None
    hub = ProfileHub(hass,entry,engine,sample_ids)
    entry.runtime_data = hub
    forwarded = panel = False
    try:
        await hub.start()
        await hass.config_entries.async_forward_entry_setups(entry,PLATFORMS)
        forwarded = True
        await register_panel(hass)
        panel = True

        async def tick(_now):
            await hub.tick()

        entry.async_on_unload(async_track_time_change(hass,tick,minute=list(range(0,60,5)),second=0))
    except Exception as exc:
        _LOGGER.warning('SOMA initialization failed (%s)',type(exc).__name__)
        if panel:
            remove_panel(hass)
        if forwarded:
            await hass.config_entries.async_unload_platforms(entry,PLATFORMS)
        await hub.close()
        raise ConfigEntryNotReady('SOMA initialization failed') from None
    return True


async def async_unload_entry(hass,entry):
    from .panel import remove_panel
    if not await hass.config_entries.async_unload_platforms(entry,PLATFORMS):
        return False
    remove_panel(hass)
    await entry.runtime_data.close()
    return True
