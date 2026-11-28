#!/usr/bin/env python3
"""Interactive local sign-in; keep the callback out of chat and shell history."""

import argparse
import getpass
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--experiment", action="store_true", help="Use compose.keyring.yaml")
    mode.add_argument("--compose-file", type=Path, help="For example, compose.ghcr.yaml")
    args = parser.parse_args()
    compose = ["docker", "compose"]
    if args.experiment:
        compose.extend(["-f", "compose.keyring.yaml"])
    elif args.compose_file:
        compose.extend(["-f", str(args.compose_file)])
    service = "keyring" if args.experiment else "bridge"
    command = [
        *compose,
        "exec",
        "-T",
        "--user",
        "1000:1000",
        service,
        "env",
        "-u",
        "HOME",
        "-u",
        "DD_CLI_ACCESS_TOKEN",
        "dd-cli",
        "login",
    ]
    result = subprocess.run([*command, "--start"], cwd=ROOT, check=False)
    if result.returncode:
        raise SystemExit(result.returncode)
    print("Open the sign-in link above. A localhost connection error after sign-in is expected.")
    callback_url = getpass.getpass("Paste the full final browser URL here (hidden): ")
    result = subprocess.run(
        [*command, "--finish", "-"], input=callback_url + "\n", text=True, cwd=ROOT, check=False
    )
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
