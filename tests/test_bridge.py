"""Offline behavioral tests; fixtures contain invented orders, never private captures."""

import copy
import importlib.util
import json
import os
import subprocess
import tempfile
import time
import unittest
from collections import deque
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from doordash_hass.cli import Cli, CliError, build_arguments
from doordash_hass.config import Config, load_config, private_write, validate_settings
from doordash_hass.protocol import Journal, request_from_payload
from doordash_hass.runtime import Runtime
from doordash_hass.tracker import Tracker, iso, normalized_order, timestamp
from doordash_hass.transport import Transport

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "ha_wire", ROOT / "custom_components/doordash/protocol.py"
)
ha_wire = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ha_wire)


class FakeCli:
    def __init__(self):
        self.calls = []
        self.rows = [
            {"order_uuid": "order-a", "store_name": "Sample Cafe", "order_date": iso(1000)}
        ]
        self.statuses = {"order-a": "placed"}
        self.error = None
        self.partial = False

    def read(self, command, arguments, purpose, **kwargs):
        self.calls.append((command, arguments))
        if self.error:
            raise CliError(self.error)
        if command == "order history":
            return {
                "success": True,
                "orders": copy.deepcopy(self.rows),
                "group_orders_partial": self.partial,
                "page_full": False,
            }
        if command == "order status":
            return {
                "success": True,
                "result": {
                    "status": self.statuses[arguments["order-uuid"]],
                    "merchant_name": "Sample Cafe",
                    "quoted_delivery_time": iso(2000),
                    "is_pickup": False,
                    "action_required": False,
                    "private_address": "MUST NOT BE PUBLISHED",
                },
            }
        return {"success": True}

    def auth_status(self):
        return {"source": "keyring", "expires_at": iso(2_000_000_000), "has_refresh_token": True}


def request(operation="read", data=None, *, now=None):
    now = time.time() if now is None else now
    return {
        "schema": 1,
        "account": "personal",
        "request_id": str(uuid4()),
        "expires_at": iso(now + 90),
        "operation": operation,
        "data": data or {},
    }


class ConfigTests(unittest.TestCase):
    def test_topic_identity(self):
        self.assertEqual(Config(host="local").base_topic, "doordash/personal")
        self.assertEqual(
            Config(host="local", root_prefix="house/dd").base_topic, "house/dd/personal"
        )
        for prefix in ("/doordash", "doordash/", "dd/+", "dd/#", "", "dd//account"):
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                Config(host="local", root_prefix=prefix)
        for account in ("bad/name", "+", "Personal", ""):
            with self.subTest(account=account), self.assertRaises(ValueError):
                Config(host="local", account=account)

    def test_settings_and_secret_permissions(self):
        for data in ({"active_interval": True}, {"idle_interval": 0}, {"unknown": 30}):
            with self.assertRaises(ValueError):
                validate_settings(data)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            private_write(path, '{"active_interval":60}')
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(path.read_text())["active_interval"], 60)

    def test_config_relative_secret_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "password").write_text("private-password\n")
            (root / "config.toml").write_text(
                '[mqtt]\nhost="local"\npassword_file="password"\n'
                '[doordash]\nauth_mode="token"\ntoken_file="token"\ndata_dir="data"\n'
            )
            config = load_config(root / "config.toml")
            self.assertEqual(config.password, "private-password")
            self.assertEqual(config.token_file, str(root / "token"))
            self.assertNotIn("private-password", repr(config))


class CliTests(unittest.TestCase):
    def test_no_mutations_or_option_injection(self):
        for command in ("order submit", "order cancel", "cart add-items", "login", "export-token"):
            with self.subTest(command=command), self.assertRaises(CliError):
                build_arguments(command, {})
        for options in ({"fulfillment": "pickup"}, {"intent": "override"}, {"help": True}):
            with self.subTest(options=options), self.assertRaises(CliError):
                build_arguments("order preview", options)
        value = "--help; $(touch /tmp/never-execute) `echo secret`"
        self.assertEqual(
            build_arguments("search", {"query": value}), ["search", f"--query={value}"]
        )

    def test_flags_repetition_and_invalid_values(self):
        args = build_arguments("search", {"price-tier": [1, 2], "dashpass-only": False})
        self.assertEqual(args, ["search", "--price-tier=1", "--price-tier=2"])
        for value in (True, {}, None, ["not-repeatable"], float("nan"), "\x00"):
            with self.subTest(value=value), self.assertRaises(CliError):
                build_arguments("menu", {"store-id": value})

    def test_environment_and_token_rotation(self):
        with tempfile.TemporaryDirectory() as directory:
            token = Path(directory) / "token"
            token.write_text("first-token")
            cli = Cli(Config(host="local", auth_mode="token", token_file=str(token)))
            with patch.dict(
                os.environ, {"SUPERVISOR_TOKEN": "never-pass", "DD_CLI_ACCESS_TOKEN": "old"}
            ):
                self.assertEqual(cli.environment()["DD_CLI_ACCESS_TOKEN"], "first-token")
                self.assertNotIn("SUPERVISOR_TOKEN", cli.environment())
                token.write_text("second-token")
                self.assertEqual(cli.environment()["DD_CLI_ACCESS_TOKEN"], "second-token")
                cli.config.auth_mode = "keyring"
                self.assertNotIn("DD_CLI_ACCESS_TOKEN", cli.environment())

    def test_json_error_is_sanitized(self):
        cli = Cli(Config(host="local"))
        output = SimpleNamespace(
            returncode=3,
            stdout="",
            stderr=json.dumps(
                {"error": {"code": "auth_expired", "message": "SECRET MUST NOT ESCAPE"}}
            ),
        )
        with patch("subprocess.run", return_value=output), self.assertRaises(CliError) as caught:
            cli.read("menu", {"store-id": "123"}, "Find dinner")
        self.assertEqual(str(caught.exception), "auth_expired")

    def test_timeout_and_intent(self):
        cli = Cli(Config(host="local"))
        output = SimpleNamespace(returncode=0, stdout='{"success":true}', stderr="")
        with patch("subprocess.run", return_value=output) as run:
            cli.read("menu", {"store-id": "123"}, "Show this menu")
            args = run.call_args.args[0]
            self.assertEqual(args[:3], ["dd-cli", "--json-output", "menu"])
            self.assertIn('user prompt/purpose: "Show this menu"', args[-1])
            self.assertNotIn("shell", run.call_args.kwargs)
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("dd-cli", 45)):
            with self.assertRaisesRegex(CliError, "timeout"):
                cli.read("menu", {}, "Find dinner")


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.now = 1500.0
        self.cli = FakeCli()
        self.config = Config(host="local")
        self.tracker = Tracker(self.config, self.cli, clock=lambda: self.now)

    def test_active_expiry_and_data_minimization(self):
        state = self.tracker.poll()
        self.assertEqual(state["active_order_count"], 1)
        self.assertEqual(timestamp(state["expires_at"]), self.now + 90)
        self.assertEqual(state["current_order"]["merchant_name"], "Sample Cafe")
        self.assertNotIn("MUST NOT BE PUBLISHED", json.dumps(state))

    def test_completed_uses_idle_expiry(self):
        self.cli.statuses["order-a"] = "completed"
        state = self.tracker.poll()
        self.assertEqual(state["active_order_count"], 0)
        self.assertEqual(timestamp(state["expires_at"]), self.now + 900)
        self.now += 30
        second = self.tracker.poll()
        self.assertEqual(len(self.cli.calls), 2)
        self.assertEqual(second["expires_at"], state["expires_at"])

    def test_failure_does_not_refresh_last_observation(self):
        self.tracker.poll()
        before = copy.deepcopy(self.tracker.orders)
        self.now += 30
        self.cli.error = "unreachable"
        with self.assertRaises(CliError):
            self.tracker.poll()
        self.assertEqual(self.tracker.orders, before)

    def test_multiple_orders_and_discovery_while_active(self):
        self.tracker.poll()
        self.cli.rows.insert(
            0, {"order_uuid": "order-b", "store_name": "Other Cafe", "order_date": iso(1700)}
        )
        self.cli.statuses["order-b"] = "scheduled"
        self.now += 300
        state = self.tracker.poll()
        self.assertEqual(state["active_order_count"], 2)
        self.assertEqual(state["current_order"]["order_uuid"], "order-b")
        self.cli.rows = []
        self.now += 300
        self.assertEqual(self.tracker.poll()["active_order_count"], 2)

    def test_pending_cap_and_explicit_resume(self):
        self.config.max_pending_checks = 2
        self.cli.statuses["order-a"] = "pending"
        self.tracker.poll()
        self.now += 30
        self.tracker.poll()
        self.now += 30
        with self.assertRaisesRegex(CliError, "tracking_limited"):
            self.tracker.poll()
        self.cli.statuses["order-a"] = "placed"
        self.assertEqual(self.tracker.poll(force=True)["active_order_count"], 1)

    def test_action_required_terminal_and_partial_history(self):
        self.cli.statuses["order-a"] = "action_required"
        self.cli.partial = True
        state = self.tracker.poll()
        self.assertTrue(state["current_order"]["action_required"])
        self.assertTrue(state["history_partial"])
        self.now += 30
        self.tracker.poll()
        self.assertEqual(len(self.cli.calls), 2)

    def test_malformed_response_is_not_idle(self):
        for raw in ({}, {"result": []}, {"result": {"status": "unexpected"}}):
            with self.subTest(raw=raw), self.assertRaises(CliError):
                normalized_order(self.cli.rows[0], raw, self.now)


class WireTests(unittest.TestCase):
    def test_absolute_expiry_including_retained_replay(self):
        now = datetime.now(UTC)
        state = Tracker(Config(host="local"), FakeCli(), clock=now.timestamp).poll()
        cache = ha_wire.AccountState("personal")
        cache.online = cache.broker_connected = True
        health = {
            "schema": 1,
            "account": "personal",
            "observed_at": now.isoformat(),
            "expires_at": (now + timedelta(seconds=90)).isoformat(),
            "auth": {},
            "settings": Config(host="local").settings,
        }
        self.assertTrue(cache.accept("health", json.dumps(health), now))
        self.assertTrue(cache.accept("state", json.dumps(state), now))
        self.assertTrue(cache.fresh(now))
        later = now + timedelta(seconds=91)
        cache.expire(later)
        self.assertFalse(cache.fresh(later))
        self.assertIsNone(cache.state)
        self.assertFalse(cache.accept("state", json.dumps(state), later))

    def test_out_of_order_and_invalid_messages(self):
        now = datetime.now(UTC)
        state = Tracker(Config(host="local"), FakeCli(), clock=now.timestamp).poll()
        cache = ha_wire.AccountState("personal")
        self.assertTrue(cache.accept("state", json.dumps(state), now))
        self.assertFalse(cache.accept("state", json.dumps(state), now))
        state["account"] = "someone_else"
        with self.assertRaises(ValueError):
            cache.accept("state", json.dumps(state), now)
        state["account"] = "personal"
        state["observed_at"] = (now + timedelta(seconds=1)).isoformat()
        state["current_order"] = {"status": "malformed"}
        with self.assertRaises(ValueError):
            cache.accept("state", json.dumps(state), now + timedelta(seconds=1))

    def test_requests_and_deadline(self):
        valid = request(now=1500)
        self.assertEqual(request_from_payload(json.dumps(valid).encode(), "personal", 1500), valid)
        for change in (
            {"schema": 2},
            {"account": "other"},
            {"request_id": "bad"},
            {"expires_at": iso(1499)},
            {"expires_at": iso(1900)},
            {"data": []},
            {"operation": "shell"},
        ):
            with self.subTest(change=change), self.assertRaises(CliError):
                request_from_payload(json.dumps({**valid, **change}).encode(), "personal", 1500)

    def test_journal_persists_no_private_payloads(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "requests.db"
            item = request(data={"purpose": "PRIVATE PROMPT MUST NOT BE STORED"})
            journal = Journal(path)
            self.assertTrue(journal.claim(item))
            self.assertFalse(journal.claim(item))
            with self.assertRaisesRegex(CliError, "request_id_conflict"):
                journal.claim({**item, "data": {"command": "different"}})
            journal.close()
            reopened = Journal(path)
            self.assertFalse(reopened.claim(item))
            reopened.close()
            self.assertNotIn(b"PRIVATE PROMPT", path.read_bytes())


class FakeTransport:
    def __init__(self):
        self.messages = []

    def publish(self, suffix, data, **kwargs):
        self.messages.append((suffix, data, kwargs))


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.transport = FakeTransport()
        self.runtime = Runtime(
            Config(host="local", data_dir=self.temporary.name),
            cli=FakeCli(),
            transport=self.transport,
        )
        self.addCleanup(self.runtime.journal.close)

    def test_settings_ack_and_persistence(self):
        result = self.runtime.execute(request("configure", {"active_interval": 60}))
        self.assertEqual(result["settings"]["active_interval"], 60)
        loaded = Runtime(
            Config(host="local", data_dir=self.temporary.name),
            cli=FakeCli(),
            transport=FakeTransport(),
        )
        self.assertEqual(loaded.config.active_interval, 60)
        loaded.journal.close()
        with self.assertRaises(ValueError):
            self.runtime.execute(request("configure", {"active_interval": 0}))
        self.assertEqual(self.runtime.config.active_interval, 60)

    def test_duplicate_queued_then_cached(self):
        pending = deque()
        item = request("help")
        payload = json.dumps(item).encode()
        self.runtime.accept(payload, pending)
        self.runtime.accept(payload, pending)
        self.assertEqual(len(pending), 1)
        self.assertEqual(self.transport.messages, [])
        self.runtime.reply(item, {"ok": "cached"})
        self.runtime.accept(payload, pending)
        self.assertEqual(self.transport.messages[-1][1]["result"], {"ok": "cached"})
        self.assertFalse(self.transport.messages[-1][2]["retain"])

    def test_expired_queued_command_never_executes(self):
        item = request("read", {"command": "menu", "purpose": "Food"}, now=1)
        with self.assertRaisesRegex(CliError, "request_expired"):
            self.runtime.execute(item)
        self.assertEqual(self.runtime.cli.calls, [])

    def test_retained_and_mqtt3_commands_never_queue(self):
        transport = object.__new__(Transport)
        transport.config = Config(host="local")
        events = []
        transport._enqueue = events.append
        message = SimpleNamespace(payload=b"{}", retain=True)
        transport._on_message(None, None, message)
        self.assertEqual(events, [])
        message.retain = False
        transport._on_message(None, None, message)
        self.assertEqual(events, [("command", b"{}")])
        events.clear()
        transport.config.protocol = 311
        transport._on_message(None, None, message)
        self.assertEqual(events, [])

    def test_bridge_error_does_not_return_a_fresh_snapshot(self):
        self.runtime.cli.error = "unreachable"
        result, error, _, _ = self.runtime.work(None)
        self.assertIsNone(result)
        self.assertEqual(error, "unreachable")


if __name__ == "__main__":
    unittest.main()
