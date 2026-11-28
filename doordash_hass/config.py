"""Configuration shared by the standalone container and HA app wrapper."""

from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from urllib.request import Request, urlopen

INTERVAL_LIMITS = {
    "active_interval": (10, 3600),
    "idle_interval": (30, 3600),
    "ttl_multiplier": (2, 10),
}


def validate_identity(root: str, account: str) -> None:
    if not isinstance(root, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", root):
        raise ValueError("root_prefix must be a topic path without leading slash or wildcards")
    if not isinstance(account, str) or not re.fullmatch(r"[a-z0-9_-]{1,64}", account):
        raise ValueError("account must be a stable lowercase alias (letters, numbers, _ or -)")


def validate_settings(values: dict) -> dict[str, int]:
    if not isinstance(values, dict) or not values or values.keys() - INTERVAL_LIMITS.keys():
        raise ValueError("Unsupported polling setting")
    for key, value in values.items():
        low, high = INTERVAL_LIMITS[key]
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{key} must be an integer from {low} to {high}")
    return dict(values)


@dataclass
class Config:
    host: str
    port: int = 1883
    username: str | None = None
    password: str | None = field(default=None, repr=False)
    tls: bool = False
    ca_file: str | None = None
    protocol: int = 5
    root_prefix: str = "doordash"
    account: str = "personal"
    name: str = "DoorDash"
    cli_path: str = "dd-cli"
    auth_mode: str = "keyring"
    token_file: str | None = None
    command_timeout: int = 45
    history_days: int = 7
    history_limit: int = 20
    include_group_orders: bool = True
    active_interval: int = 30
    idle_interval: int = 300
    ttl_multiplier: int = 3
    max_pending_checks: int = 10
    max_status_checks: int = 2880
    data_dir: str = ".bridge-data"
    tracking_purpose: str = "Show my DoorDash order status in Home Assistant."

    def __post_init__(self):
        validate_identity(self.root_prefix, self.account)
        validate_settings(self.settings)
        if self.protocol not in (5, 311) or self.auth_mode not in ("keyring", "token"):
            raise ValueError("Unsupported MQTT protocol or auth_mode")
        if not self.host or not 1 <= self.port <= 65535:
            raise ValueError("MQTT host and valid port are required")
        if not 1 <= self.history_limit <= 100 or not 1 <= self.history_days <= 365:
            raise ValueError("Invalid history window")
        if not 5 <= self.command_timeout <= 120:
            raise ValueError("command_timeout must be 5..120 seconds")
        if self.max_pending_checks < 1 or self.max_status_checks < 1:
            raise ValueError("Status check limits must be positive")
        if self.auth_mode == "token" and not self.token_file:
            raise ValueError("token auth requires token_file")

    @property
    def base_topic(self) -> str:
        return f"{self.root_prefix}/{self.account}"

    @property
    def settings(self) -> dict[str, int]:
        return {key: getattr(self, key) for key in INTERVAL_LIMITS}


def load_config(path: Path) -> Config:
    with path.open("rb") as file:
        raw = tomllib.load(file)
    values = {**raw.get("mqtt", {}), **raw.get("doordash", {})}
    password_file = values.pop("password_file", None)
    for key in ("token_file", "ca_file", "data_dir"):
        if values.get(key):
            values[key] = str((path.parent / values[key]).resolve())
    if password_file:
        values["password"] = (path.parent / password_file).read_text().strip()
    return Config(**values)


def load_app_config(path: Path = Path("/data/options.json")) -> Config:
    options = json.loads(path.read_text())
    request = Request(
        "http://supervisor/services/mqtt",
        headers={"Authorization": f"Bearer {os.environ['SUPERVISOR_TOKEN']}"},
    )
    with urlopen(request, timeout=15) as response:
        broker = json.load(response)["data"]
    return Config(
        host=broker["host"],
        port=broker["port"],
        username=broker.get("username"),
        password=broker.get("password"),
        tls=broker.get("ssl", False),
        root_prefix=options.get("root_prefix", "doordash"),
        account=options.get("account", "personal"),
        name=options.get("name", "DoorDash"),
        auth_mode=options.get("auth_mode", "keyring"),
        token_file=options.get("token_file") or None,
        active_interval=options.get("active_interval", 30),
        idle_interval=options.get("idle_interval", 300),
        ttl_multiplier=options.get("ttl_multiplier", 3),
        data_dir="/data/bridge",
        cli_path="/opt/dd-cli/dd-cli",
        tracking_purpose=options.get("tracking_purpose", Config.tracking_purpose),
    )


def private_write(path: Path, text: str) -> None:
    """Atomic replacement without briefly creating world-readable state."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
