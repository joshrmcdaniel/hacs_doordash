"""Response actions usable by Extended OpenAI Conversation and HA LLM tools."""

import json

import probatio as vol
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .const import DOMAIN

COMMAND_SCHEMA = vol.Schema(
    {
        vol.Required("entry_id"): str,
        vol.Required("command"): str,
        vol.Optional("arguments_json", default="{}"): str,
        vol.Optional("purpose", default=""): str,
    }
)


def voice_enabled(entry):
    return entry.options.get("voice_enabled", entry.data.get("voice_enabled", False))


def load_skill(hass):
    data = hass.data[DOMAIN]
    return {
        "skill": data["skill"],
        "read_only": True,
        "accounts": [
            {
                "entry_id": coordinator.entry.entry_id,
                "name": coordinator.entry.title,
                "account": coordinator.account,
            }
            for coordinator in data["coordinators"].values()
            if voice_enabled(coordinator.entry)
        ],
    }


async def command(hass, data):
    coordinator = hass.data[DOMAIN]["coordinators"].get(data["entry_id"])
    if not coordinator or not voice_enabled(coordinator.entry):
        raise HomeAssistantError("Enable voice commands in the DoorDash integration options")
    try:
        raw = data.get("arguments_json", "{}")
        # HA's script template renderer can turn a JSON string into an object.
        arguments = raw if isinstance(raw, dict) else json.loads(raw)
        if not isinstance(arguments, dict):
            raise ValueError
    except (ValueError, TypeError) as exc:
        raise HomeAssistantError("arguments_json must contain a JSON object") from exc
    name = data["command"]
    if name == "status":
        if not coordinator.cache.fresh(dt_util.utcnow()):
            return {
                "ok": False,
                "error": "stale",
                "message": "Order status is unavailable or expired.",
            }
        return {"ok": True, "state": coordinator.cache.state}
    if name == "refresh":
        return await coordinator.async_request("refresh")
    if name == "help":
        return await coordinator.async_request("help", arguments)
    return await coordinator.async_request(
        "read",
        {
            "command": name,
            "arguments": arguments,
            "purpose": data.get("purpose", ""),
        },
    )


def register_services(hass):
    async def handle_skill(call):
        return load_skill(hass)

    async def handle_command(call):
        return await command(hass, call.data)

    hass.services.async_register(
        DOMAIN,
        "load_skill",
        handle_skill,
        schema=vol.Schema({}),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        "command",
        handle_command,
        schema=COMMAND_SCHEMA.extend(
            {
                vol.Optional("arguments_json", default="{}"): vol.Any(str, dict),
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
