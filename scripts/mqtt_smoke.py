#!/usr/bin/env python3
"""Real-broker round trip using invented orders and no DoorDash credentials."""

import json
import queue
import sys
import tempfile
import threading
import time
from pathlib import Path
from uuid import uuid4

import paho.mqtt.client as mqtt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from test_bridge import FakeCli  # noqa: E402

from doordash_hass.config import Config  # noqa: E402
from doordash_hass.runtime import Runtime  # noqa: E402
from doordash_hass.tracker import iso  # noqa: E402


def main():
    host = sys.argv[1] if len(sys.argv) > 1 else "localhost"
    messages = queue.Queue()
    connected = threading.Event()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)

    def on_connect(client, userdata, flags, reason, properties):
        if reason.is_failure:
            return
        client.subscribe("doordash/personal/#", qos=1)
        connected.set()

    client.on_connect = on_connect
    client.on_message = lambda client, userdata, message: messages.put(
        (message.topic, message.payload)
    )
    client.connect(host, 1883)
    client.loop_start()
    assert connected.wait(10), "Broker connection failed"
    runtime_holder, errors = [], []
    stop_requested = threading.Event()

    def make_request():
        return {
            "schema": 1,
            "account": "personal",
            "request_id": str(uuid4()),
            "expires_at": iso(time.time() + 30),
            "operation": "read",
            "data": {"command": "menu", "arguments": {"store-id": "123"}, "purpose": "Test read"},
        }

    def send(request, retained=False):
        client.publish(
            "doordash/personal/command", json.dumps(request), qos=1, retain=retained
        ).wait_for_publish(timeout=5)

    def wait_for(suffix, predicate=lambda data: True):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            topic, payload = messages.get(timeout=max(0.1, deadline - time.monotonic()))
            if topic.endswith("/" + suffix):
                data = json.loads(payload)
                if predicate(data):
                    return data
        raise AssertionError(f"No {suffix} received")

    retained = make_request()
    send(retained, retained=True)
    with tempfile.TemporaryDirectory() as directory:
        cli = FakeCli()

        def run():
            try:
                runtime = Runtime(Config(host=host, data_dir=directory), cli=cli)
                runtime_holder.append(runtime)
                if stop_requested.is_set():
                    runtime.stop.set()
                runtime.run()
            except Exception as exc:
                errors.append(type(exc).__name__)

        thread = threading.Thread(target=run)
        thread.start()
        try:
            state = wait_for("state")
            assert state["active_order_count"] == 1
            assert not any(command == "menu" for command, _ in cli.calls)
            item = make_request()
            send(item)
            response = wait_for("response", lambda data: data["request_id"] == item["request_id"])
            assert response["ok"] is True
            send(item)
            wait_for("response", lambda data: data["request_id"] == item["request_id"])
            assert sum(command == "menu" for command, _ in cli.calls) == 1
            send(make_request(), retained=True)
            time.sleep(0.3)
            assert sum(command == "menu" for command, _ in cli.calls) == 1
            config = {**make_request(), "operation": "configure", "data": {"active_interval": 60}}
            send(config)
            result = wait_for("response", lambda data: data["request_id"] == config["request_id"])
            assert result["result"]["settings"]["active_interval"] == 60
            assert not errors, errors
        finally:
            stop_requested.set()
            if runtime_holder:
                runtime_holder[0].stop.set()
            thread.join(timeout=10)
            client.disconnect()
            client.loop_stop()
            assert not thread.is_alive(), "Runtime did not stop"
    print("PASS: MQTT 5 state, responses, deduplication, retained-command rejection and settings")


if __name__ == "__main__":
    main()
