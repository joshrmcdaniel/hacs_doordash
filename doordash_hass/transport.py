"""MQTT network callbacks only enqueue work; CLI subprocesses run elsewhere."""

from __future__ import annotations

import json
import logging
import math
import queue
import time

from .config import Config
from .protocol import MAX_COMMAND_BYTES
from .tracker import timestamp

LOGGER = logging.getLogger(__name__)


class Transport:
    def __init__(self, config: Config, events: queue.Queue):
        import paho.mqtt.client as mqtt

        self.mqtt, self.config, self.events = mqtt, config, events
        self.connected = False
        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"dd-{config.root_prefix.replace('/', '-')}-{config.account}",
            protocol=mqtt.MQTTv5 if config.protocol == 5 else mqtt.MQTTv311,
        )
        self.client.max_queued_messages_set(32)
        self.client.max_inflight_messages_set(8)
        self.client.reconnect_delay_set(1, 60)
        if config.username:
            self.client.username_pw_set(config.username, config.password)
        if config.tls:
            self.client.tls_set(ca_certs=config.ca_file)
        self.client.will_set(f"{config.base_topic}/availability", "offline", qos=1, retain=True)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    def _enqueue(self, event):
        try:
            self.events.put_nowait(event)
        except queue.Full:
            LOGGER.warning("MQTT event queue full; dropping event")

    def _on_connect(self, client, userdata, flags, reason, properties):
        if reason.is_failure:
            LOGGER.error("MQTT connection rejected (code %s)", reason.value)
            return
        self.connected = True
        if self.config.protocol == 5:
            # retainAsPublished preserves RETAIN even on live deliveries: reject all
            # retained commands, not just those replayed at subscription time.
            options = self.mqtt.SubscribeOptions(qos=1, retainAsPublished=True)
            client.subscribe(f"{self.config.base_topic}/command", options=options)
        else:
            client.subscribe(f"{self.config.base_topic}/command", qos=1)
        self._enqueue(("connected", None))

    def _on_disconnect(self, client, userdata, flags, reason, properties):
        self.connected = False

    def _on_message(self, client, userdata, message):
        if self.config.protocol != 5:
            # MQTT 3.1.1 cannot preserve RETAIN on live forwarding. Passive tracking
            # still works; command transport requires MQTT 5 for this invariant.
            return
        if message.retain or len(message.payload) > MAX_COMMAND_BYTES:
            return
        self._enqueue(("command", message.payload))

    def start(self):
        self.client.connect_async(self.config.host, self.config.port, keepalive=30)
        self.client.loop_start()

    def publish(self, suffix: str, data, *, retain=True):
        if not self.connected:
            return
        payload = data if isinstance(data, str) else json.dumps(data, separators=(",", ":"))
        properties = None
        if isinstance(data, dict) and data.get("expires_at"):
            remaining = timestamp(data["expires_at"]) - time.time()
            if remaining <= 0:
                return
            if self.config.protocol == 5:
                properties = self.mqtt.Properties(self.mqtt.PacketTypes.PUBLISH)
                properties.MessageExpiryInterval = max(1, math.ceil(remaining))
        self.client.publish(
            f"{self.config.base_topic}/{suffix}",
            payload,
            qos=1,
            retain=retain,
            properties=properties,
        )

    def close(self):
        if self.connected:
            result = self.client.publish(
                f"{self.config.base_topic}/availability",
                "offline",
                qos=1,
                retain=True,
            )
            try:
                result.wait_for_publish(timeout=2)
            except RuntimeError:
                pass
        self.client.disconnect()
        self.client.loop_stop()
