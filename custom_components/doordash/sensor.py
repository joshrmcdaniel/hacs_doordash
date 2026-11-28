"""Order sensors plus credential and bridge diagnostics."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory

from .entity import DoorDashEntity
from .protocol import date

SENSORS = {
    "status": "Order status",
    "merchant": "Merchant",
    "eta": "Estimated arrival",
    "active_count": "Active orders",
    "last_update": "Last update",
    "auth_status": "Authentication",
    "token_expiry": "Token expiry",
    "bridge_status": "Bridge status",
}


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(
        DoorDashSensor(entry.runtime_data, key, name) for key, name in SENSORS.items()
    )


class DoorDashSensor(DoorDashEntity, SensorEntity):
    def __init__(self, coordinator, key, name):
        diagnostic = key in ("auth_status", "token_expiry", "bridge_status")
        super().__init__(coordinator, key, name, diagnostic=diagnostic)
        if diagnostic:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        if key in ("eta", "last_update", "token_expiry"):
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
        self._attr_icon = "mdi:food"

    @property
    def native_value(self):
        if self.key == "status":
            return self.current.get("status", "idle")
        if self.key == "merchant":
            return self.current.get("merchant_name")
        if self.key == "active_count":
            return self.snapshot.get("active_order_count")
        if self.key == "bridge_status":
            return self.health.get("error_code") or self.health.get("status")
        if self.key == "auth_status":
            auth = self.health.get("auth", {})
            return auth.get("error_code") or ("signed_in" if auth.get("source") else "unknown")
        if self.key == "token_expiry":
            value = self.health.get("auth", {}).get("expires_at")
        elif self.key == "eta":
            if self.current.get("status") in (
                "completed",
                "cancelled",
                "order_declined",
                "not_found",
            ):
                return None
            key = (
                "estimated_pickup_time" if self.current.get("is_pickup") else "quoted_delivery_time"
            )
            value = self.current.get(key)
        else:
            value = self.snapshot.get("observed_at")
        try:
            return date(value) if value else None
        except (ValueError, TypeError, AttributeError):
            return None

    @property
    def extra_state_attributes(self):
        if self.key == "status":
            # Deliberate field selection even if a publisher adds new/private fields.
            return {
                "order_uuid": self.current.get("order_uuid"),
                "observed_at": self.current.get("observed_at"),
                "expires_at": self.snapshot.get("expires_at"),
                "history_partial": self.snapshot.get("history_partial"),
                "history_truncated": self.snapshot.get("history_truncated"),
                "orders": [
                    {
                        key: order.get(key)
                        for key in (
                            "order_uuid",
                            "status",
                            "merchant_name",
                            "is_pickup",
                            "action_required",
                            "quoted_delivery_time",
                            "estimated_pickup_time",
                            "observed_at",
                        )
                    }
                    for order in self.snapshot.get("orders", [])
                ],
            }
        if self.key == "auth_status":
            auth = self.health.get("auth", {})
            return {key: auth.get(key) for key in ("source", "has_refresh_token", "expired")}
        return None
