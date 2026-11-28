"""Delivery and bridge availability indicators."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.util import dt as dt_util

from .entity import DoorDashEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(
        [
            DoorDashBinarySensor(entry.runtime_data, "active", "Order active"),
            DoorDashBinarySensor(entry.runtime_data, "action_required", "Action required"),
            DoorDashBinarySensor(entry.runtime_data, "bridge_connected", "Bridge connected"),
        ]
    )


class DoorDashBinarySensor(DoorDashEntity, BinarySensorEntity):
    def __init__(self, coordinator, key, name):
        super().__init__(coordinator, key, name, diagnostic=key == "bridge_connected")
        if key == "bridge_connected":
            self._attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        elif key == "action_required":
            self._attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def available(self):
        return True if self.key == "bridge_connected" else super().available

    @property
    def is_on(self):
        if self.key == "bridge_connected":
            return self.coordinator.cache.alive(dt_util.utcnow())
        if self.key == "active":
            return self.snapshot.get("active_order_count", 0) > 0
        return any(order.get("action_required") for order in self.snapshot.get("orders", []))
