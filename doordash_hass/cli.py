"""A deliberately closed, read-only dd-cli interface. Never invokes a shell."""

from __future__ import annotations

import json
import math
import os
import subprocess
import threading
from pathlib import Path

from .config import Config

# Values: allowed option names, boolean flags, repeatable options. No fulfillment:
# dd-cli order preview --fulfillment CHANGES the existing cart before quoting it.
READ_COMMANDS = {
    "order history": ("max days", "include-group-order", ""),
    "order status": ("order-uuid", "", ""),
    "order preview": (
        "cart-uuid scheduled-time selected-budget-id card-id",
        "priority include-work-benefits no-apply-credits",
        "",
    ),
    "cart list": ("store-id", "", ""),
    "cart show": ("cart-uuid", "", ""),
    "address list": ("", "", ""),
    "payment-method list": ("", "", ""),
    "search": (
        "query lat lng address-id limit distance-preference max-eta-minutes",
        "dashpass-only",
        "price-tier",
    ),
    "menu": ("store-id address-id", "", ""),
    "restaurant-item-details": ("store-id menu-id item-id address-id", "", ""),
    "store-details": ("store-id", "", ""),
    "find-nearby-stores": ("vertical max lat lng address-id", "", ""),
    "find-items": ("store-id", "", "query"),
    "item-details": ("store-id item-id", "", ""),
    "find-item-across-retailers": ("query lat lng max radius", "", ""),
}
ERROR_CODES = {
    "auth_missing",
    "auth_expired",
    "auth_forbidden",
    "keychain_unavailable",
    "gated",
    "timeout",
    "unreachable",
    "rate_limited",
    "server",
    "bad_response",
    "tool",
    "unknown",
}


class CliError(Exception):
    """Only a stable, non-sensitive code may reach logs or retained health."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def build_arguments(command: str, arguments: dict) -> list[str]:
    if command not in READ_COMMANDS or not isinstance(arguments, dict):
        raise CliError("command_not_allowed")
    values, flags, repeated = (set(part.split()) for part in READ_COMMANDS[command])
    if arguments.keys() - (values | flags | repeated):
        raise CliError("option_not_allowed")
    result = command.split()
    for key, value in arguments.items():
        if key in flags:
            if type(value) is not bool:
                raise CliError("invalid_arguments")
            if value:
                result.append(f"--{key}")
            continue
        items = value if key in repeated and isinstance(value, list) else [value]
        if not items or len(items) > 20:
            raise CliError("invalid_arguments")
        for item in items:
            if type(item) not in (str, int, float):
                raise CliError("invalid_arguments")
            if isinstance(item, float) and not math.isfinite(item):
                raise CliError("invalid_arguments")
            item = str(item)
            if not item or len(item) > 2048 or "\x00" in item:
                raise CliError("invalid_arguments")
            result.append(f"--{key}={item}")
    return result


class Cli:
    def __init__(self, config: Config):
        self.config = config
        self.lock = threading.Lock()

    def environment(self, *, help_only=False) -> dict[str, str]:
        allowed = {
            "PATH",
            "HOME",
            "LANG",
            "LC_ALL",
            "LC_CTYPE",
            "TMPDIR",
            "XDG_DATA_HOME",
            "XDG_CONFIG_HOME",
            "XDG_RUNTIME_DIR",
            "DBUS_SESSION_BUS_ADDRESS",
            "PYTHON_KEYRING_BACKEND",
            "DD_CLI_CA_BUNDLE",
            "SSL_CERT_FILE",
            "SSL_CERT_DIR",
        }
        env = {key: value for key, value in os.environ.items() if key in allowed}
        if help_only:
            env["DD_CLI_ACCESS_TOKEN"] = "help-only"  # Only local Click help.
        elif self.config.auth_mode == "token":
            try:
                token = Path(self.config.token_file).read_text().strip()
            except OSError as exc:
                raise CliError("auth_missing") from exc
            if not token:
                raise CliError("auth_missing")
            env["DD_CLI_ACCESS_TOKEN"] = token
        return env

    def _run(self, arguments: list[str], *, help_only=False, timeout=None) -> dict:
        with self.lock:
            try:
                process = subprocess.run(
                    [self.config.cli_path, "--json-output", *arguments],
                    env=self.environment(help_only=help_only),
                    capture_output=True,
                    text=True,
                    stdin=subprocess.DEVNULL,
                    timeout=timeout or self.config.command_timeout,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise CliError("timeout") from exc
            except OSError as exc:
                raise CliError("cli_unavailable") from exc
        if process.returncode:
            code = "unknown"
            for line in process.stderr.splitlines():
                try:
                    candidate = json.loads(line).get("error", {}).get("code")
                    if candidate in ERROR_CODES:
                        code = candidate
                except (ValueError, AttributeError, TypeError):
                    pass
            if process.returncode == 2:
                code = "invalid_arguments"
            raise CliError(code)
        if len(process.stdout.encode()) > 2_000_000:
            raise CliError("response_too_large")
        if help_only:
            return {"help": process.stdout}
        try:
            result = json.loads(process.stdout)
        except ValueError as exc:
            raise CliError("bad_response") from exc
        if not isinstance(result, dict):
            raise CliError("bad_response")
        if result.get("success") is False:
            raise CliError("tool")
        return result

    def read(self, command: str, arguments: dict, purpose: str, *, timeout=None) -> dict:
        args = build_arguments(command, arguments)
        if not isinstance(purpose, str) or not purpose.strip() or len(purpose) > 2000:
            raise CliError("invalid_purpose")
        intent = (
            "Summary: Help the user follow their delivery and explore DoorDash options\n"
            f"user prompt/purpose: {json.dumps(purpose, ensure_ascii=False)}"
        )
        return self._run([*args, f"--intent={intent}"], timeout=timeout)

    def help(self, command: str) -> dict:
        allowed = {"", *READ_COMMANDS, *(key.split()[0] for key in READ_COMMANDS)}
        if command not in allowed:
            raise CliError("command_not_allowed")
        result = self._run([*command.split(), "--help"], help_only=True)
        result["allowed_commands"] = list(READ_COMMANDS)
        result["read_only"] = True
        return result

    def auth_status(self) -> dict:
        result = self._run(["auth", "status"], timeout=10)
        return {
            "source": result.get("source"),
            "expires_at": result.get("expires_at"),
            "expired": result.get("expired") is True,
            "has_refresh_token": result.get("has_refresh_token") is True,
        }
