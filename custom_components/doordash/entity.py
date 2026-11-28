"""Stable account-level entities, independent of container replacement."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN


class DoorDashEntity(CoordinatorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, key, name, *, diagnostic=False):
        super().__init__(coordinator)
        self.key = key
        self.diagnostic = diagnostic
        self._attr_unique_id = f"{coordinator.base}:{key}"
        self._attr_name = name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.base)},
            name=coordinator.entry.title,
            manufacturer="joshrmcdaniel",
            model="dd-cli MQTT bridge",
        )

    @property
    def available(self):
        cache = self.coordinator.cache
        return cache.alive(dt_util.utcnow()) if self.diagnostic else cache.fresh(dt_util.utcnow())

    @property
    def snapshot(self):
        return self.coordinator.cache.state or {}

    @property
    def current(self):
        return self.snapshot.get("current_order") or {}

    @property
    def health(self):
        return self.coordinator.cache.health or {}
