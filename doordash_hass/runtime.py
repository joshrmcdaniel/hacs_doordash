"""Single CLI worker, independent heartbeats, expiring correlated requests."""

from __future__ import annotations

import json
import logging
import queue
import threading
import time
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

from . import __version__
from .cli import Cli, CliError
from .config import Config, private_write, validate_settings
from .protocol import MAX_RESPONSE_BYTES, Journal, request_from_payload
from .tracker import Tracker, iso, timestamp
from .transport import Transport

LOGGER = logging.getLogger(__name__)


class Runtime:
    def __init__(self, config: Config, *, cli=None, transport=None):
        self.config = config
        self.data_dir = Path(config.data_dir)
        self.settings_file = self.data_dir / "settings.json"
        if self.settings_file.exists():
            for key, value in validate_settings(json.loads(self.settings_file.read_text())).items():
                setattr(config, key, value)
        self.cli = cli or Cli(config)
        self.tracker = Tracker(config, self.cli)
        self.events = queue.Queue(maxsize=64)
        self.transport = transport or Transport(config, self.events)
        self.journal = Journal(self.data_dir / "requests.sqlite3")
        self.bridge_id = str(uuid4())
        self.stop = threading.Event()
        self.state = None
        self.auth = {}
        self.error = None
        self.auth_error = None
        self.next_poll = 0.0
        self.failures = 0
        self.responses = OrderedDict()

    def discovery(self):
        self.transport.publish(
            "discovery",
            {
                "schema": 1,
                "account": self.config.account,
                "root_prefix": self.config.root_prefix,
                "name": self.config.name,
                "bridge_id": self.bridge_id,
                "version": __version__,
                "capabilities": (
                    ["orders", "read_only_commands", "poll_settings"]
                    if self.config.protocol == 5
                    else ["orders"]
                ),
            },
        )
        self.transport.publish("availability", "online")
        # Absolute expiry is preserved on reconnect. Transport drops expired snapshots.
        if self.state:
            self.transport.publish("state", self.state)
        self.heartbeat()

    def heartbeat(self):
        now = time.time()
        self.transport.publish(
            "health",
            {
                "schema": 1,
                "account": self.config.account,
                "bridge_id": self.bridge_id,
                "observed_at": iso(now),
                "expires_at": iso(now + 90),
                "status": "error" if self.error else "ok",
                "error_code": self.error,
                "auth": {**self.auth, "error_code": self.auth_error},
                "settings": self.config.settings,
                "version": __version__,
                "read_only": True,
                "commands_enabled": self.config.protocol == 5,
            },
        )

    def execute(self, request: dict | None):
        if request is None:
            return self.tracker.poll(stopping=self.stop.is_set)
        remaining = timestamp(request["expires_at"]) - time.time()
        if remaining <= 0:
            raise CliError("request_expired")
        data = request.get("data", {})
        operation = request["operation"]
        if operation == "refresh":
            return self.tracker.poll(
                force=True, deadline=timestamp(request["expires_at"]), stopping=self.stop.is_set
            )
        if operation == "configure":
            values = validate_settings(data)
            settings = {**self.config.settings, **values}
            private_write(self.settings_file, json.dumps(settings))
            for key, value in settings.items():
                setattr(self.config, key, value)
            return {"settings": settings}
        if operation == "help":
            return self.cli.help(data.get("command", ""))
        return self.cli.read(
            data.get("command", ""),
            data.get("arguments", {}),
            data.get("purpose", ""),
            timeout=min(remaining, self.config.command_timeout),
        )

    def work(self, request):
        # Keep local credential inspection off the heartbeat/network thread too.
        try:
            result, error = self.execute(request), None
        except CliError as exc:
            result, error = None, exc.code
        except (ValueError, TypeError, KeyError):
            result, error = None, "invalid_request"
        except Exception:
            # Exception text may contain CLI output or credentials.
            LOGGER.error("Bridge operation failed unexpectedly")
            result, error = None, "internal_error"
        try:
            auth, auth_error = self.cli.auth_status(), None
        except CliError as exc:
            auth, auth_error = {}, exc.code
        return result, error, auth, auth_error

    def reply(self, request, result=None, error=None):
        response = {
            "schema": 1,
            "account": self.config.account,
            "request_id": request["request_id"],
            "expires_at": request["expires_at"],
            "ok": error is None,
        }
        if error:
            response["error"] = {"code": error}
        else:
            response["result"] = result
        if len(json.dumps(response).encode()) > MAX_RESPONSE_BYTES:
            response.pop("result", None)
            response.update(ok=False, error={"code": "response_too_large"})
        self.responses[request["request_id"]] = response
        while len(self.responses) > 64:
            self.responses.popitem(last=False)
        self.transport.publish("response", response, retain=False)

    def accept(self, payload: bytes, pending: deque):
        try:
            request = request_from_payload(payload, self.config.account, time.time())
        except CliError:
            return
        try:
            claimed = self.journal.claim(request)
        except CliError as exc:
            self.reply(request, error=exc.code)
            return
        if not claimed:
            if cached := self.responses.get(request["request_id"]):
                self.transport.publish("response", cached, retain=False)
            elif not any(item["request_id"] == request["request_id"] for item in pending):
                # Includes IDs persisted across restart and requests currently in flight.
                # In-flight requests keep their original response; do not invent an ACK.
                if request["request_id"] != getattr(self, "inflight_id", None):
                    self.reply(request, error="already_processed")
            return
        if len(pending) >= 32:
            self.reply(request, error="busy")
        else:
            pending.append(request)

    def run(self):
        self.transport.start()
        pending, future, request = deque(), None, None
        next_heartbeat = 0.0
        try:
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="dd-cli") as executor:
                while not self.stop.is_set():
                    now = time.time()
                    try:
                        event, payload = self.events.get(timeout=0.2)
                        if event == "connected":
                            self.discovery()
                        else:
                            self.accept(payload, pending)
                    except queue.Empty:
                        pass
                    if future and future.done():
                        result, error, self.auth, self.auth_error = future.result()
                        polling = request is None or request["operation"] == "refresh"
                        if polling:
                            self.error = error
                            if error:
                                self.failures += 1
                                LOGGER.warning("Order polling failed (%s)", error)
                            else:
                                self.failures = 0
                                self.state = {**result, "bridge_id": self.bridge_id}
                                self.transport.publish("state", self.state)
                            interval = (
                                self.config.active_interval
                                if self.tracker.active
                                else self.config.idle_interval
                            )
                            if error:
                                interval = min(900, max(interval, 30 * 2 ** min(self.failures, 5)))
                                if error == "gated":
                                    interval = float("inf")  # Explicit refresh/restart only.
                            self.next_poll = time.time() + interval
                        if request:
                            self.reply(request, result, error)
                            if not error and request["operation"] == "configure":
                                self.next_poll = 0
                        self.heartbeat()
                        future, self.inflight_id = None, None
                    if not future:
                        if pending:
                            request = pending.popleft()
                            self.inflight_id = request["request_id"]
                            future = executor.submit(self.work, request)
                        elif now >= self.next_poll:
                            request = None
                            future = executor.submit(self.work, None)
                    if now >= next_heartbeat:
                        self.heartbeat()
                        next_heartbeat = now + 30
        finally:
            self.transport.close()
            self.journal.close()
