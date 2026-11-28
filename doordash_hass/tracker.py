"""Normalize actual dd-cli history/status envelopes without exposing order details."""

from __future__ import annotations

from datetime import UTC, datetime
from time import time

from .cli import Cli, CliError
from .config import Config

TERMINAL = {"completed", "cancelled", "order_declined", "action_required", "not_found"}
STATUSES = TERMINAL | {
    "pending",
    "placed",
    "scheduled",
    "store_confirmed",
    "ready_for_pickup",
    "dasher_assigned",
    "dasher_at_store",
    "picked_up",
    "dasher_nearby",
}
TIMES = (
    "quoted_delivery_time",
    "actual_delivery_time",
    "delivery_window_start",
    "delivery_window_end",
    "estimated_pickup_time",
    "actual_pickup_time",
    "status_updated_at",
)


def iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, UTC).isoformat()


def timestamp(value: str) -> float:
    if not isinstance(value, str):
        raise ValueError("Expected UTC timestamp")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Timestamp must include timezone")
    return result.timestamp()


def normalized_order(history: dict, payload: dict, observed: float) -> dict:
    raw = payload.get("result")
    if not isinstance(raw, dict):
        raise CliError("bad_response")
    status = raw.get("status") or "not_found"
    if status not in STATUSES:
        raise CliError("unknown_order_status")
    order = {
        "order_uuid": history["order_uuid"],
        "status": status,
        "merchant_name": str(raw.get("merchant_name") or history.get("store_name") or "")[:255],
        "is_pickup": raw.get("is_pickup") is True,
        "action_required": status == "action_required" or raw.get("action_required") is True,
        "order_date": history.get("order_date"),
        "observed_at": iso(observed),
    }
    for key in TIMES:
        try:
            order[key] = iso(timestamp(raw[key])) if raw.get(key) else None
        except (ValueError, TypeError, OverflowError):
            order[key] = None
    return order


class Tracker:
    def __init__(self, config: Config, cli: Cli, clock=time):
        self.config, self.cli, self.clock = config, cli, clock
        self.orders: dict[str, dict] = {}
        self.history: dict[str, dict] = {}
        self.checks: dict[str, int] = {}
        self.pending: dict[str, int] = {}
        self.last_history = 0.0
        self.partial = False
        self.truncated = False

    @property
    def active(self) -> bool:
        return any(order["status"] not in TERMINAL for order in self.orders.values())

    def poll(self, *, force=False, deadline=None, stopping=lambda: False) -> dict:
        config, now = self.config, self.clock()

        def read(command, arguments):
            if stopping():
                raise CliError("stopping")
            remaining = deadline - self.clock() if deadline else config.command_timeout
            if remaining <= 0:
                raise CliError("request_expired")
            return self.cli.read(
                command,
                arguments,
                config.tracking_purpose,
                timeout=min(remaining, config.command_timeout),
            )

        if force:
            self.checks.clear()
            self.pending.clear()
        if force or not self.last_history or now - self.last_history >= config.idle_interval:
            history = read(
                "order history",
                {
                    "max": config.history_limit,
                    "days": config.history_days,
                    "include-group-order": config.include_group_orders,
                },
            )
            rows = history.get("orders")
            if not isinstance(rows, list) or any(
                not isinstance(row, dict) or not isinstance(row.get("order_uuid"), str)
                for row in rows
            ):
                raise CliError("bad_response")
            active_ids = {
                key for key, value in self.orders.items() if value["status"] not in TERMINAL
            }
            self.history = {
                **{key: self.history[key] for key in active_ids},
                **{row["order_uuid"]: row for row in rows},
            }
            self.orders = {key: value for key, value in self.orders.items() if key in self.history}
            self.checks = {key: value for key, value in self.checks.items() if key in self.history}
            self.pending = {
                key: value for key, value in self.pending.items() if key in self.history
            }
            self.partial = history.get("group_orders_partial") is True
            self.truncated = history.get("page_full") is True
            self.last_history = now
        for key, row in self.history.items():
            previous = self.orders.get(key)
            if previous and previous["status"] in TERMINAL and not force:
                continue
            if self.checks.get(key, 0) >= config.max_status_checks:
                raise CliError("tracking_limited")
            if self.pending.get(key, 0) >= config.max_pending_checks:
                raise CliError("tracking_limited")
            self.checks[key] = self.checks.get(key, 0) + 1
            payload = read("order status", {"order-uuid": key})
            order = normalized_order(row, payload, self.clock())
            self.orders[key] = order
            self.pending[key] = self.pending.get(key, 0) + 1 if order["status"] == "pending" else 0
        orders = sorted(
            self.orders.values(), key=lambda item: item.get("order_date") or "", reverse=True
        )
        active = [order for order in orders if order["status"] not in TERMINAL]
        expires = self.last_history + config.idle_interval * config.ttl_multiplier
        if active:
            expires = min(
                expires,
                *(
                    timestamp(order["observed_at"]) + config.active_interval * config.ttl_multiplier
                    for order in active
                ),
            )
        return {
            "schema": 1,
            "account": config.account,
            "observed_at": iso(self.clock()),
            "expires_at": iso(expires),
            "orders": orders,
            "current_order": next(iter(active or orders), None),
            "active_order_count": len(active),
            "history_partial": self.partial,
            "history_truncated": self.truncated,
        }
