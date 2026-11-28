"""Container supervisor for a private D-Bus session and persistent Secret Service."""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from .cli_distribution import DistributionError, resolve_cli
from .config import load_app_config, load_config
from .runtime import Runtime


def prepare_directories():
    for path in ("/data/bridge", "/data/keyring", "/data/config", "/data/cli", "/run/doordash"):
        directory = Path(path)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.getuid() == 0:
            os.chown(directory, 1000, 1000)
        directory.chmod(0o700)
    if os.getuid() == 0:
        os.setgroups([])
        os.setgid(1000)
        os.setuid(1000)
    # Let passwd resolve the actual service user's home after dropping root.
    os.environ.pop("HOME", None)
    os.environ.pop("DD_CLI_ACCESS_TOKEN", None)
    os.environ.pop("SUPERVISOR_TOKEN", None)


def start_keyring(password: bytes):
    """No host bus, privileged mode, desktop session, or plaintext keyring backend."""
    bus = subprocess.Popen(
        ["dbus-daemon", "--session", "--nofork", "--address=unix:path=/run/doordash/bus"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            if Path("/run/doordash/bus").exists():
                break
            if bus.poll() is not None:
                raise RuntimeError("D-Bus exited")
            time.sleep(0.05)
        subprocess.run(
            [
                "gnome-keyring-daemon",
                "--unlock",
                "--components=secrets",
                "--control-directory=/run/doordash/keyring",
            ],
            input=password,
            capture_output=True,
            timeout=15,
            check=True,
        )
        # Prove that the service is unlocked before running dd-cli. This stores
        # only a disposable local probe, never a DoorDash credential.
        marker = "doordash-keyring-probe"
        subprocess.run(
            ["secret-tool", "store", "--label=DoorDash startup probe", "application", marker],
            input=b"unlocked",
            capture_output=True,
            timeout=10,
            check=True,
        )
        lookup = subprocess.run(
            ["secret-tool", "lookup", "application", marker],
            capture_output=True,
            timeout=10,
            check=True,
        )
        if lookup.stdout.strip() != b"unlocked":
            raise RuntimeError("Secret Service probe failed")
        subprocess.run(
            ["secret-tool", "clear", "application", marker],
            capture_output=True,
            timeout=10,
            check=True,
        )
    except Exception:
        bus.terminate()
        bus.wait(timeout=5)
        raise
    return bus


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("/config/config.toml"))
    parser.add_argument(
        "--app", action="store_true", default=os.environ.get("DOORDASH_MODE") == "app"
    )
    parser.add_argument(
        "--keyring-only", action="store_true", help="Run the isolated auth experiment"
    )
    args = parser.parse_args()
    os.umask(0o077)
    stop = threading.Event()
    bus = runtime = None
    try:
        config = (
            None
            if args.keyring_only
            else (load_app_config() if args.app else load_config(args.config))
        )
        keyring = args.keyring_only or config.auth_mode == "keyring"
        password = None
        if keyring:
            password_file = os.environ.get(
                "DD_KEYRING_PASSWORD_FILE", "/run/secrets/keyring-password"
            )
            if args.app:
                options = json.loads(Path("/data/options.json").read_text())
                password_file = options["keyring_password_file"]
            password = Path(password_file).read_bytes().rstrip(b"\r\n")
            if not password or b"\n" in password or b"\x00" in password:
                raise ValueError("Use a nonempty single-line keyring password")
        prepare_directories()
        if config and config.cli_path in ("dd-cli", "/opt/dd-cli/dd-cli"):
            config.cli_path = str(resolve_cli())
        if keyring:
            bus = start_keyring(password)
            password = None
            print(
                "Private Secret Service unlocked; dd-cli login can now use the keyring.", flush=True
            )
        if config:
            runtime = Runtime(config)
            stop = runtime.stop
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
        if runtime:
            runtime.run()
        else:
            while not stop.wait(1):
                if bus.poll() is not None:
                    raise RuntimeError("D-Bus exited")
    except DistributionError as exc:
        print(f"DoorDash CLI setup failed: {exc}", file=sys.stderr)
        sys.exit(1)
    except Exception as exc:
        # Captured process failures may contain credentials; never print exception text.
        print(
            f"Container startup/runtime failed ({type(exc).__name__}). See the setup guide.",
            file=sys.stderr,
        )
        sys.exit(1)
    finally:
        if bus and bus.poll() is None:
            bus.terminate()
            try:
                bus.wait(timeout=5)
            except subprocess.TimeoutExpired:
                bus.kill()


if __name__ == "__main__":
    main()
