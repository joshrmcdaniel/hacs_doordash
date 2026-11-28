"""Explicit refresh also resumes bounded polling of a stuck order."""

from homeassistant.components.button import ButtonEntity

from .entity import DoorDashEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([RefreshButton(entry.runtime_data)])


class RefreshButton(DoorDashEntity, ButtonEntity):
    _attr_icon = "mdi:refresh"

    def __init__(self, coordinator):
        super().__init__(coordinator, "refresh", "Refresh orders", diagnostic=True)

    async def async_press(self):
        await self.coordinator.async_request("refresh")
