"""Register a local, native sidebar with server-side profile permissions panel."""
from pathlib import Path
from homeassistant.components import frontend,panel_custom
from homeassistant.components.http import StaticPathConfig
from .const import DOMAIN
PATH='dodena-soma';STATIC='/dodena_soma_static'
async def register_panel(hass):
    if not hass.data.get(DOMAIN+'_static'):
        await hass.http.async_register_static_paths([StaticPathConfig(STATIC,str(Path(__file__).parent/'frontend'),False)])
        hass.data[DOMAIN+'_static']=True
    await panel_custom.async_register_panel(hass,frontend_url_path=PATH,webcomponent_name='dodena-soma-panel-v012',sidebar_title='SOMA',sidebar_icon='mdi:heart-pulse',module_url=STATIC+'/panel-v012.js',require_admin=False,embed_iframe=False,config={})
def remove_panel(hass):frontend.async_remove_panel(hass,PATH)
