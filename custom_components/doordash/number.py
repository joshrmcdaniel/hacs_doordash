"""Polling controls display only settings acknowledged by the bridge."""

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.exceptions import HomeAssistantError

from .const import INTERVALS
from .entity import DoorDashEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(PollNumber(entry.runtime_data, key) for key in INTERVALS)


class PollNumber(DoorDashEntity, NumberEntity):
    _attr_mode = NumberMode.BOX
    _attr_native_step = 1
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, key):
        low, high, name = INTERVALS[key]
        super().__init__(coordinator, key, name, diagnostic=True)
        self._attr_native_min_value, self._attr_native_max_value = low, high
        if key != "ttl_multiplier":
            self._attr_native_unit_of_measurement = UnitOfTime.SECONDS

    @property
    def native_value(self):
        return self.health.get("settings", {}).get(self.key)

    async def async_set_native_value(self, value):
        if isinstance(value, float) and not value.is_integer():
            raise HomeAssistantError("Polling values must be whole numbers")
        result = await self.coordinator.async_request("configure", {self.key: int(value)})
        if result.get("settings", {}).get(self.key) != int(value):
            raise HomeAssistantError("Bridge did not acknowledge the requested setting")
        # Health is the authoritative applied configuration; never optimistic UI state.
