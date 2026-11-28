"""MQTT push coordinator and command request/response correlation."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import timedelta
from uuid import uuid4

from homeassistant.components import mqtt
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import COMMAND_TIMEOUT, DOMAIN
from .protocol import AccountState, date, decode, identity

LOGGER = logging.getLogger(__name__)


class DoorDashCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        super().__init__(hass, LOGGER, name=DOMAIN, config_entry=entry)
        self.entry = entry
        self.account = entry.data["account"]
        self.base = identity(entry.data["root_prefix"], self.account)
        self.cache = AccountState(self.account)
        self.pending = {}
        self.unsubscribes = []
        self.cancel_timer = None

    async def async_start(self):
        if not await mqtt.async_wait_for_mqtt_client(self.hass):
            raise ConfigEntryNotReady("Configure Home Assistant's MQTT integration first")
        self.cache.broker_connected = mqtt.is_connected(self.hass)
        self.unsubscribes.append(
            mqtt.async_subscribe_connection_status(self.hass, self._connection)
        )
        try:
            for suffix in ("availability", "state", "health", "response"):
                self.unsubscribes.append(
                    await mqtt.async_subscribe(
                        self.hass,
                        f"{self.base}/{suffix}",
                        self._message,
                        qos=1,
                    )
                )
        except Exception:
            self.async_close()
            raise
        self._notify()

    @callback
    def _connection(self, connected):
        self.cache.broker_connected = connected
        if not connected:
            self._fail_pending("MQTT disconnected")
        self._notify()

    @callback
    def _message(self, message):
        kind = message.topic.rsplit("/", 1)[1]
        try:
            if kind == "availability":
                self.cache.online = message.payload == "online"
            elif kind == "response":
                if message.retain:
                    return
                response = decode(message.payload, self.account)
                if date(response["expires_at"]) <= dt_util.utcnow():
                    return
                future = self.pending.get(response.get("request_id"))
                if future and not future.done() and type(response.get("ok")) is bool:
                    future.set_result(response)
                return
            else:
                if not self.cache.accept(kind, message.payload, dt_util.utcnow()):
                    return
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            LOGGER.debug("Ignoring invalid DoorDash %s payload", kind)
            return
        self._notify()

    @callback
    def _notify(self, _now=None):
        self.cache.expire(dt_util.utcnow())
        if self.cancel_timer:
            self.cancel_timer()
            self.cancel_timer = None
        deadlines = [
            date(data["expires_at"]) for data in (self.cache.state, self.cache.health) if data
        ]
        if deadlines:
            self.cancel_timer = async_track_point_in_utc_time(
                self.hass,
                self._notify,
                min(deadlines),
            )
        self.async_set_updated_data(self.cache)

    async def async_request(self, operation, data=None):
        if not self.cache.alive(dt_util.utcnow()):
            raise HomeAssistantError("DoorDash bridge is unavailable")
        if not self.cache.health.get("commands_enabled", True):
            raise HomeAssistantError("Enable MQTT 5 on the bridge to use commands")
        if len(self.pending) >= 16:
            raise HomeAssistantError("DoorDash bridge is busy")
        request_id = str(uuid4())
        request = {
            "schema": 1,
            "account": self.account,
            "request_id": request_id,
            "expires_at": (dt_util.utcnow() + timedelta(seconds=COMMAND_TIMEOUT)).isoformat(),
            "operation": operation,
            "data": data or {},
        }
        encoded = json.dumps(request)
        if len(encoded.encode()) > 32_768:
            raise HomeAssistantError("DoorDash request is too large")
        future = self.hass.loop.create_future()
        self.pending[request_id] = future
        try:
            async with asyncio.timeout(COMMAND_TIMEOUT):
                await mqtt.async_publish(
                    self.hass,
                    f"{self.base}/command",
                    encoded,
                    qos=1,
                    retain=False,
                )
                response = await future
            if not response["ok"]:
                code = response.get("error", {}).get("code", "unknown")
                if not isinstance(code, str) or not code.replace("_", "").isalnum():
                    code = "unknown"
                raise HomeAssistantError(f"DoorDash command failed: {code[:64]}")
            return response.get("result", {})
        except TimeoutError as exc:
            raise HomeAssistantError("DoorDash bridge did not respond before the deadline") from exc
        finally:
            self.pending.pop(request_id, None)
            if not future.done():
                future.cancel()

    @callback
    def _fail_pending(self, message):
        for future in self.pending.values():
            if not future.done():
                future.set_exception(HomeAssistantError(message))

    @callback
    def async_close(self):
        for unsubscribe in self.unsubscribes:
            unsubscribe()
        self.unsubscribes.clear()
        if self.cancel_timer:
            self.cancel_timer()
            self.cancel_timer = None
        self._fail_pending("DoorDash integration unloaded")
