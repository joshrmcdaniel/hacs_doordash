"""Native DoorDash integration. Credentials and dd-cli stay on the bridge."""

from pathlib import Path

from homeassistant.helpers import llm as ha_llm

from .const import DOMAIN, PLATFORMS
from .coordinator import DoorDashCoordinator
from .llm import DoorDashAPI
from .voice import register_services


async def async_setup_entry(hass, entry):
    if DOMAIN not in hass.data:
        skill_path = Path(__file__).parent / "skills" / "doordash-read" / "SKILL.md"
        skill = await hass.async_add_executor_job(skill_path.read_text)
        hass.data[DOMAIN] = {
            "skill": skill,
            "coordinators": {},
            "unregister_api": ha_llm.async_register_api(hass, DoorDashAPI(hass)),
        }
        register_services(hass)
    coordinator = DoorDashCoordinator(hass, entry)
    try:
        await coordinator.async_start()
        entry.runtime_data = coordinator
        hass.data[DOMAIN]["coordinators"][entry.entry_id] = coordinator
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        coordinator.async_close()
        hass.data[DOMAIN]["coordinators"].pop(entry.entry_id, None)
        _cleanup_if_empty(hass)
        raise
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass, entry):
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    entry.runtime_data.async_close()
    data = hass.data[DOMAIN]
    data["coordinators"].pop(entry.entry_id, None)
    _cleanup_if_empty(hass)
    return True


def _cleanup_if_empty(hass):
    data = hass.data[DOMAIN]
    if not data["coordinators"]:
        data["unregister_api"]()
        hass.services.async_remove(DOMAIN, "load_skill")
        hass.services.async_remove(DOMAIN, "command")
        hass.data.pop(DOMAIN)
