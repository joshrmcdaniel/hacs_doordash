#!/usr/bin/env python3
"""Capture private, read-only CLI samples for verifying response fields."""

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / ".secrets"
INTENT = (
    "Summary: Help the user see DoorDash order progress in their Home Assistant instance\n"
    'user prompt/purpose: "I have access to the dd-cli and want to create an integration '
    'to show order status within my hass instance"'
)


def main():
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    env = os.environ.copy()
    token_file = PRIVATE / "dd-cli-token"
    if token_file.is_file():
        env["DD_CLI_ACCESS_TOKEN"] = token_file.read_text().strip()

    def capture(name, args):
        result = subprocess.run(
            ["dd-cli", "--json-output", "order", *args, "--intent", INTENT],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode:
            # Never print raw output: it can contain account data.
            raise SystemExit(f"dd-cli {args[0]} failed (exit {result.returncode}).")
        data = json.loads(result.stdout)
        fd = os.open(PRIVATE / name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as output:
            json.dump(data, output, indent=2)
        return data

    history = capture("history.json", ["history", "--max", "5", "--days", "7"])
    body = history.get("result", history)
    orders = body.get("orders", []) if isinstance(body, dict) else []
    for index, order in enumerate(orders[:2]):
        if isinstance(order, dict) and order.get("order_uuid"):
            capture(f"status-{index}.json", ["status", "--order-uuid", order["order_uuid"]])
    print("Saved private history/status samples in .secrets/. No orders were changed.")


if __name__ == "__main__":
    main()
