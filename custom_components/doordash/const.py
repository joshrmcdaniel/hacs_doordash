"""DoorDash integration constants."""

DOMAIN = "doordash"
PLATFORMS = ["sensor", "binary_sensor", "button", "number"]
DEFAULT_PREFIX = "doordash"
COMMAND_TIMEOUT = 90
INTERVALS = {
    "active_interval": (10, 3600, "Active polling interval"),
    "idle_interval": (30, 3600, "Order discovery interval"),
    "ttl_multiplier": (2, 10, "Expiry multiplier"),
}
