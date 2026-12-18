"""Database setup and credential reconfiguration, analogous to Home Inventory."""
import voluptuous as vol
from homeassistant import config_entries
from .const import DOMAIN,DATABASE,TITLE
from .database import probe,DatabaseSafetyError
from .model_io import preload, ModelResourceError

class SomaConfigFlow(config_entries.ConfigFlow,domain=DOMAIN):
    VERSION=1
    async def check(self,data):
        try:
            await self.hass.async_add_executor_job(preload)
            await self.hass.async_add_executor_job(probe,data)
        except ModelResourceError as exc:
            import logging
            logging.getLogger(__name__).error("%s", exc)
            return {"base":"invalid_resources"}
        except ImportError:return {'base':'missing_driver'}
        except DatabaseSafetyError:return {'base':'unsafe_database'}
        except Exception:return {'base':'cannot_connect'}
        return {}
    async def async_step_user(self,user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if self._async_current_entries():return self.async_abort(reason='already_configured')
        errors={}
        if user_input is not None:
            data={**user_input,'database':DATABASE};errors=await self.check(data)
            if not errors:return self.async_create_entry(title=TITLE,data=data)
        schema=vol.Schema({vol.Required('host',default='core-mariadb'):str,vol.Required('port',default=3306):vol.All(vol.Coerce(int),vol.Range(min=1,max=65535)),vol.Required('username',default=DATABASE):str,vol.Required('password'):str})
        return self.async_show_form(step_id='user',data_schema=schema,errors=errors)
    async def async_step_reconfigure(self,user_input=None):
        entry=self._get_reconfigure_entry();errors={}
        if user_input is not None:
            errors=await self.check({**entry.data,**user_input})
            if not errors:return self.async_update_reload_and_abort(entry,data_updates=user_input,reason='reconfigure_successful')
        return self.async_show_form(step_id='reconfigure',data_schema=vol.Schema({vol.Required('username',default=entry.data['username']):str,vol.Required('password'):str}),errors=errors)
