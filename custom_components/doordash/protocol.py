"""Self-contained wire validation; this HACS package needs no bridge dependency."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime


def identity(root: str, account: str) -> str:
    if not isinstance(root, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", root):
        raise ValueError("Invalid root prefix")
    if not isinstance(account, str) or not re.fullmatch(r"[a-z0-9_-]{1,64}", account):
        raise ValueError("Invalid account alias")
    return f"{root}/{account}"


def date(value: str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Timezone required")
    return result.astimezone(UTC)


def decode(payload, account: str | None = None) -> dict:
    if len(payload) > 1_000_000:
        raise ValueError("Oversized payload")
    data = json.loads(payload)
    if not isinstance(data, dict) or data.get("schema") != 1:
        raise ValueError("Unsupported schema")
    if account is not None and data.get("account") != account:
        raise ValueError("Wrong account")
    return data


def validate_state(data: dict) -> None:
    orders = data.get("orders")
    if not isinstance(orders, list) or len(orders) > 200:
        raise ValueError("Invalid orders")
    for order in orders:
        if not isinstance(order, dict) or not all(
            isinstance(order.get(key), str) for key in ("order_uuid", "status", "merchant_name")
        ):
            raise ValueError("Invalid order")
        if (
            type(order.get("action_required")) is not bool
            or type(order.get("is_pickup")) is not bool
        ):
            raise ValueError("Invalid flags")
        date(order["observed_at"])
        for key in ("quoted_delivery_time", "estimated_pickup_time"):
            if order.get(key) is not None:
                date(order[key])
    current = data.get("current_order")
    if current is not None and current not in orders:
        raise ValueError("Invalid primary order")
    count = data.get("active_order_count")
    if type(count) is not int or not 0 <= count <= len(orders):
        raise ValueError("Invalid active count")


class AccountState:
    """Absolute deadlines survive retained replay and quiet MQTT connections."""

    def __init__(self, account: str):
        self.account = account
        self.state: dict | None = None
        self.health: dict | None = None
        self.online = False
        self.broker_connected = False
        self.latest: dict[str, datetime] = {}

    def accept(self, kind: str, payload, now: datetime) -> bool:
        data = decode(payload, self.account)
        observed, expires = date(data["observed_at"]), date(data["expires_at"])
        # Allow small clock skew without adding any time to the absolute deadline.
        if (observed - now).total_seconds() > 5 or not observed < expires or expires <= now:
            return False
        if (expires - observed).total_seconds() > 36_000:
            return False
        if kind in self.latest and observed <= self.latest[kind]:
            return False
        if kind == "state":
            validate_state(data)
        elif kind == "health":
            if not isinstance(data.get("auth"), dict) or not isinstance(data.get("settings"), dict):
                raise ValueError("Invalid health")
            for key, low, high in (
                ("active_interval", 10, 3600),
                ("idle_interval", 30, 3600),
                ("ttl_multiplier", 2, 10),
            ):
                value = data["settings"].get(key)
                if type(value) is not int or not low <= value <= high:
                    raise ValueError("Invalid polling setting")
        else:
            raise ValueError("Unknown message kind")
        self.latest[kind] = observed
        setattr(self, kind, data)
        return True

    def expire(self, now: datetime):
        for key in ("state", "health"):
            data = getattr(self, key)
            if data and date(data["expires_at"]) <= now:
                setattr(self, key, None)

    def alive(self, now: datetime) -> bool:
        return bool(
            self.broker_connected
            and self.online
            and self.health
            and date(self.health["expires_at"]) > now
        )

    def fresh(self, now: datetime) -> bool:
        return bool(self.alive(now) and self.state and date(self.state["expires_at"]) > now)
