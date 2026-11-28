"""Optional native LLM API; no separate conversation agent or runtime."""

import probatio as vol
from homeassistant.helpers import llm

from .const import DOMAIN
from .voice import COMMAND_SCHEMA, command, load_skill


class LoadSkillTool(llm.Tool):
    name = "doordash_load_skill"
    description = "Load instructions and available accounts before using DoorDash tools."
    integration = DOMAIN
    parameters = vol.Schema({})
    annotations = llm.ToolAnnotations(
        read_only=True, destructive=False, idempotent=True, open_world=False
    )

    async def async_call(self, hass, tool_input, llm_context):
        return llm.ToolResult(data=load_skill(hass))


class CommandTool(llm.Tool):
    name = "doordash_command"
    description = (
        "Read DoorDash status, search, menus, or existing cart previews. Load the skill first."
    )
    integration = DOMAIN
    parameters = COMMAND_SCHEMA
    annotations = llm.ToolAnnotations(
        read_only=True, destructive=False, idempotent=True, open_world=True
    )

    async def async_call(self, hass, tool_input, llm_context):
        return llm.ToolResult(data=await command(hass, COMMAND_SCHEMA(tool_input.tool_args)))


class DoorDashAPI(llm.API):
    def __init__(self, hass):
        super().__init__(hass=hass, id=DOMAIN, name="DoorDash (read only)")

    async def async_get_api_instance(self, llm_context):
        return llm.APIInstance(
            api=self,
            llm_context=llm_context,
            api_prompt=(
                "For DoorDash requests, call doordash_load_skill first and follow its "
                "read-only workflow. Select an account from the returned accounts."
            ),
            tools=[LoadSkillTool(), CommandTool()],
        )
