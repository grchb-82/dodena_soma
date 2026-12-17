"""Opt-in publication of derived scalar model values as native HA entities."""
from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from .runtime import SIGNAL
from .const import DOMAIN
from .model_io import load
from .model_engine import number,State

async def async_setup_entry(hass,entry,async_add_entities):
    specs=[s for i in range(16) for s in load(f'group_{i:02}')['sensor'] if s.get('state_class')=='measurement']
    async_add_entities([SomaSensor(entry.runtime_data,s) for s in specs])
class SomaSensor(SensorEntity):
    _attr_should_poll=False
    def __init__(self,runtime,spec):
        self.runtime=runtime;self.key=spec['default_entity_id'];self._attr_unique_id=runtime.entry.entry_id+'_'+self.key
        self._attr_name='SOMA '+spec['name'];self._attr_icon=spec.get('icon');self._attr_native_unit_of_measurement=spec.get('unit_of_measurement');self._attr_state_class='measurement'
        self._attr_entity_registry_enabled_default=False
    @property
    def available(self):return bool(self.runtime.last_success and self.runtime.settings['input_boolean.fitness_soma_publish'] and number(self.runtime.values.get(self.key,State()).state) is not None)
    @property
    def native_value(self):return number(self.runtime.values.get(self.key,State()).state) if self.available else None
    async def async_added_to_hass(self):self.async_on_remove(async_dispatcher_connect(self.hass,SIGNAL,self.async_write_ha_state))
