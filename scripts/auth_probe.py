#!/usr/bin/env python3
"""Inspect/persist safe auth metadata; prove renewal only after real expiry."""

import argparse
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

BASELINE = Path("/data/bridge/auth-baseline.json")


def status():
    env = {**os.environ}
    env.pop("DD_CLI_ACCESS_TOKEN", None)
    env.pop("HOME", None)
    process = subprocess.run(
        ["dd-cli", "--json-output", "auth", "status"],
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    try:
        result = json.loads(process.stdout)
    except ValueError:
        raise SystemExit(
            "Auth status failed; sign in locally. No raw credential output was printed."
        ) from None
    safe = {
        key: result.get(key) for key in ("source", "expires_at", "expired", "has_refresh_token")
    }
    print(json.dumps(safe, indent=2))
    if safe["source"] not in ("keyring", "keychain") or safe["has_refresh_token"] is not True:
        raise SystemExit("A keyring credential with a refresh token has not been established.")
    return safe, env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", choices=("status", "baseline", "renewal"), default="status", nargs="?"
    )
    args = parser.parse_args()
    current, env = status()
    if args.mode == "baseline":
        BASELINE.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(BASELINE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as file:
            json.dump(current, file)
        print("Baseline saved. Recreate the container and run status to verify persistence.")
    elif args.mode == "renewal":
        previous = json.loads(BASELINE.read_text())
        expiry = datetime.fromisoformat(previous["expires_at"].replace("Z", "+00:00"))
        if datetime.now(UTC) < expiry:
            raise SystemExit("Baseline access token has not expired; renewal is not yet testable.")
        intent = (
            "Summary: Help the user verify unattended Home Assistant order tracking\n"
            'user prompt/purpose: "Verify token renewal in the DoorDash container."'
        )
        process = subprocess.run(
            [
                "dd-cli",
                "--json-output",
                "order",
                "history",
                "--max=1",
                "--days=1",
                f"--intent={intent}",
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        try:
            response = json.loads(process.stdout)
        except ValueError:
            response = {"success": False}
        if process.returncode or response.get("success") is False:
            raise SystemExit("Read after expiry failed. Renewal remains unverified.")
        refreshed, _ = status()
        new_expiry = datetime.fromisoformat(refreshed["expires_at"].replace("Z", "+00:00"))
        if current["expires_at"] != previous["expires_at"]:
            raise SystemExit(
                "Credential changed before this probe; use an isolated baseline to prove renewal."
            )
        if new_expiry <= datetime.now(UTC) or new_expiry <= expiry:
            raise SystemExit("No later access-token expiry observed. Renewal remains unverified.")
        print("PASS: same expired keyring credential renewed during a successful read.")


if __name__ == "__main__":
    main()
