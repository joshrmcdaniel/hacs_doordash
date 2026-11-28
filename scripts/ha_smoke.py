#!/usr/bin/env python3
"""Exercise integration lifecycle, entities, actions and timers in real HA Core.

Run using the matching HA container. MQTT delivery is simulated; the separate
mqtt_smoke.py exercises a real broker. No live HA or DoorDash account is used.
"""

import asyncio
import json
import sys
import tempfile
from datetime import timedelta
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def main():
    from homeassistant.config_entries import ConfigEntries, ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers import llm
    from homeassistant.util import dt as dt_util

    from custom_components.doordash import async_setup_entry, async_unload_entry
    from custom_components.doordash import coordinator as module
    from custom_components.doordash.binary_sensor import DoorDashBinarySensor
    from custom_components.doordash.config_flow import DoorDashConfigFlow
    from custom_components.doordash.number import PollNumber
    from custom_components.doordash.sensor import DoorDashSensor
    from custom_components.doordash.voice import command

    with tempfile.TemporaryDirectory() as directory:
        hass = HomeAssistant(directory)
        hass.config_entries = ConfigEntries(hass, {})
        entry = ConfigEntry(
            domain="doordash",
            title="Test account",
            version=1,
            minor_version=1,
            source="user",
            data={"account": "test", "root_prefix": "doordash", "voice_enabled": True},
            options={},
            unique_id="doordash/test",
            discovery_keys=MappingProxyType({}),
            subentries_data=None,
        )
        subscriptions, published = {}, []

        async def subscribe(_hass, topic, callback, **kwargs):
            subscriptions[topic] = callback
            return lambda: subscriptions.pop(topic, None)

        async def publish(_hass, topic, payload, **kwargs):
            published.append((topic, payload, kwargs))
            request = json.loads(payload)
            response = {
                "schema": 1,
                "account": "test",
                "request_id": request["request_id"],
                "expires_at": request["expires_at"],
                "ok": True,
                "result": {"settings": request["data"]},
            }
            subscriptions["doordash/test/response"](
                SimpleNamespace(
                    topic="doordash/test/response",
                    payload=json.dumps(response),
                    retain=False,
                )
            )

        with (
            patch.object(module.mqtt, "async_wait_for_mqtt_client", AsyncMock(return_value=True)),
            patch.object(module.mqtt, "is_connected", return_value=True),
            patch.object(module.mqtt, "async_subscribe", subscribe),
            patch.object(module.mqtt, "async_publish", publish),
            patch.object(
                module.mqtt, "async_subscribe_connection_status", return_value=lambda: None
            ),
            patch.object(hass.config_entries, "async_forward_entry_setups", AsyncMock()),
            patch.object(
                hass.config_entries, "async_unload_platforms", AsyncMock(return_value=True)
            ),
        ):
            await async_setup_entry(hass, entry)
            coordinator = entry.runtime_data
            now = dt_util.utcnow()
            envelope = {
                "schema": 1,
                "account": "test",
                "observed_at": now.isoformat(),
                "expires_at": (now + timedelta(seconds=0.2)).isoformat(),
            }
            health = {
                **envelope,
                "auth": {"source": "keyring", "has_refresh_token": True},
                "settings": {"active_interval": 30, "idle_interval": 300, "ttl_multiplier": 3},
            }
            state = {**envelope, "orders": [], "current_order": None, "active_order_count": 0}
            for suffix, payload in (
                ("availability", "online"),
                ("health", health),
                ("state", state),
            ):
                subscriptions[f"doordash/test/{suffix}"](
                    SimpleNamespace(
                        topic=f"doordash/test/{suffix}",
                        payload=payload if isinstance(payload, str) else json.dumps(payload),
                        retain=True,
                    )
                )
            sensor = DoorDashSensor(coordinator, "status", "Order status")
            connected = DoorDashBinarySensor(coordinator, "bridge_connected", "Bridge connected")
            assert sensor.available and sensor.native_value == "idle"
            assert connected.is_on
            result = await hass.services.async_call(
                "doordash",
                "load_skill",
                {},
                blocking=True,
                return_response=True,
            )
            assert result["accounts"][0]["entry_id"] == entry.entry_id
            result = await command(hass, {"entry_id": entry.entry_id, "command": "status"})
            assert result["ok"] is True
            number = PollNumber(coordinator, "active_interval")
            await number.async_set_native_value(60.0)
            assert json.loads(published[-1][1])["operation"] == "configure"
            assert published[-1][2]["retain"] is False
            assert number.native_value == 30  # No optimistic value before health confirms it.
            assert any(api.id == "doordash" for api in llm.async_get_apis(hass))
            flow = DoorDashConfigFlow()
            flow.hass = hass
            assert (await flow.async_step_user())["step_id"] == "user"
            invalid = await flow.async_step_user(
                {"account": "test", "root_prefix": "/bad", "name": "DD"}
            )
            assert invalid["errors"]["base"] == "invalid_topic"
            await asyncio.sleep(0.3)  # Real HA timer must expire without another MQTT message.
            assert not sensor.available and not connected.is_on
            stale = await command(hass, {"entry_id": entry.entry_id, "command": "status"})
            assert stale["error"] == "stale"
            await async_unload_entry(hass, entry)
            assert not subscriptions and coordinator.cancel_timer is None
            assert "doordash" not in hass.data
            assert not hass.services.has_service("doordash", "command")
        await hass.async_stop()
    print("PASS: HA lifecycle, actions, entities, config flow, MQTT correlation and TTL timer")


if __name__ == "__main__":
    asyncio.run(main())
