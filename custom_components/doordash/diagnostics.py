"""Diagnostics intentionally omit account names, order IDs, and command data."""


async def async_get_config_entry_diagnostics(hass, entry):
    coordinator = entry.runtime_data
    health = coordinator.cache.health or {}
    return {
        "schema": 1,
        "broker_connected": coordinator.cache.broker_connected,
        "bridge_online": coordinator.cache.online,
        "has_state": coordinator.cache.state is not None,
        "version": health.get("version"),
        "error_code": health.get("error_code"),
        "settings": health.get("settings"),
        "auth": {
            key: health.get("auth", {}).get(key)
            for key in (
                "source",
                "expired",
                "has_refresh_token",
                "error_code",
            )
        },
    }
