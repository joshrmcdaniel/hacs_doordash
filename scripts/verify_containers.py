#!/usr/bin/env python3
"""Build and test isolated containers without accessing real HA or DoorDash data."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from prepare_bundle import prepare

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli-dir", type=Path, default=ROOT / "dd-cli-v0.2.6-linux-amd64")
    parser.add_argument("--ha-image", default="ghcr.io/home-assistant/home-assistant:2026.11.2")
    parser.add_argument(
        "--ha-only", action="store_true", help="Repeat only the HA integration check"
    )
    args = parser.parse_args()
    os.umask(0o077)
    results_dir = ROOT / ".test-results"
    results_dir.mkdir(exist_ok=True, mode=0o700)
    results = {"started_at": time.time(), "checks": {}, "passed": False}
    nonce = uuid4().hex[:10]
    network, volume = f"dd-test-{nonce}", f"dd-keyring-test-{nonce}"
    keyring, broker = f"dd-keyring-{nonce}", f"dd-broker-{nonce}"
    image = "doordash-hass:local"
    context = ROOT / "build" / f"verification-{nonce}"
    log_path = results_dir / ("ha.log" if args.ha_only else "containers.log")
    log = log_path.open("w")

    def docker(*arguments, input=None, timeout=600, check=True):
        process = subprocess.run(
            ["docker", *arguments],
            input=input,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=ROOT,
        )
        log.write(process.stdout + process.stderr)
        log.flush()
        if check and process.returncode:
            raise RuntimeError(f"docker {arguments[0]} failed; see {log_path}")
        return process

    def record(name):
        results["checks"][name] = "passed"
        print(f"PASS: {name}", flush=True)

    if args.ha_only:
        try:
            with tempfile.TemporaryDirectory(prefix="ha-", dir=results_dir) as temporary:
                source = Path(temporary)
                shutil.copytree(
                    ROOT / "custom_components",
                    source / "custom_components",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
                )
                (source / "scripts").mkdir()
                shutil.copy2(ROOT / "scripts/ha_smoke.py", source / "scripts/ha_smoke.py")
                docker(
                    "run",
                    "--rm",
                    "--network",
                    "none",
                    "--entrypoint",
                    "python",
                    "--mount",
                    f"type=bind,src={source},dst=/workspace,readonly",
                    args.ha_image,
                    "/workspace/scripts/ha_smoke.py",
                    timeout=120,
                )
                record("home_assistant_integration")
                results["passed"] = True
        except Exception as exc:
            results["error"] = str(exc)
            print(f"FAILED: {exc}", file=sys.stderr)
        finally:
            log.close()
            (results_dir / "ha.json").write_text(json.dumps(results, indent=2))
        raise SystemExit(0 if results["passed"] else 1)

    try:
        docker("info", "--format", "{{.ServerVersion}}", timeout=30)
        prepare(args.cli_dir, context)
        print("Building Debian bridge image…", flush=True)
        docker("build", "-t", image, str(context), timeout=1200)
        record("image_build")
        with tempfile.TemporaryDirectory(prefix="fixtures-", dir=results_dir) as temporary:
            fixtures = Path(temporary)
            test_source = fixtures / "source"
            test_source.mkdir()
            for folder in ("custom_components", "doordash_hass", "tests"):
                shutil.copytree(
                    ROOT / folder,
                    test_source / folder,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
                )
            (test_source / "scripts").mkdir()
            for name in ("ha_smoke.py", "mqtt_smoke.py"):
                shutil.copy2(ROOT / "scripts" / name, test_source / "scripts" / name)
            (fixtures / "password").write_text(uuid4().hex)
            (fixtures / "mosquitto.conf").write_text(
                "listener 1883\nallow_anonymous true\npersistence false\n"
            )
            (fixtures / "mosquitto.conf").chmod(0o644)
            docker("volume", "create", volume)
            docker(
                "run",
                "-d",
                "--name",
                keyring,
                "--init",
                "--network",
                "none",
                "--security-opt",
                "no-new-privileges:true",
                "--tmpfs",
                "/run/doordash:mode=0700",
                "--mount",
                f"type=volume,src={volume},dst=/data",
                "--mount",
                f"type=bind,src={fixtures / 'password'},dst=/run/secrets/keyring-password,readonly",
                image,
                "--keyring-only",
            )

            def ready(expected=1):
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    logs = docker("logs", keyring, check=False)
                    running = docker("inspect", "-f", "{{.State.Running}}", keyring).stdout.strip()
                    if running != "true":
                        raise RuntimeError("Keyring container exited; see containers.log")
                    if logs.stdout.count("Private Secret Service unlocked") >= expected:
                        return
                    time.sleep(0.5)
                raise RuntimeError("Keyring startup timed out")

            ready()
            record("unprivileged_keyring_unlock")
            docker(
                "exec",
                "--user",
                "1000:1000",
                "-i",
                keyring,
                "secret-tool",
                "store",
                "--label=Persistence test",
                "application",
                nonce,
                input="test-value",
            )
            docker("restart", keyring)
            ready(2)
            lookup = docker(
                "exec",
                "--user",
                "1000:1000",
                keyring,
                "secret-tool",
                "lookup",
                "application",
                nonce,
            )
            if lookup.stdout.strip() != "test-value":
                raise RuntimeError("Secret Service persistence check failed")
            record("keyring_persistence")
            auth = docker(
                "exec",
                "--user",
                "1000:1000",
                keyring,
                "env",
                "-u",
                "HOME",
                "dd-cli",
                "--json-output",
                "auth",
                "status",
                check=False,
            )
            # No sign-in is expected. This verifies the real packaged CLI starts in
            # this Debian image; saved login and renewal need the separate auth probe.
            if auth.returncode not in (0, 3):
                raise RuntimeError("Packaged CLI did not run in the container")
            if "keychain_unavailable" in auth.stderr or "Traceback" in auth.stderr:
                raise RuntimeError("CLI could not use the container credential backend")
            record("packaged_cli_auth_status")
            docker("network", "create", network)
            docker(
                "run",
                "-d",
                "--name",
                broker,
                "--network",
                network,
                "--mount",
                f"type=bind,src={fixtures / 'mosquitto.conf'},"
                "dst=/mosquitto/config/mosquitto.conf,readonly",
                "eclipse-mosquitto:2",
            )
            time.sleep(1)
            docker(
                "run",
                "--rm",
                "--network",
                network,
                "--entrypoint",
                "python",
                "--mount",
                f"type=bind,src={test_source},dst=/workspace,readonly",
                image,
                "/workspace/scripts/mqtt_smoke.py",
                broker,
                timeout=60,
            )
            record("mqtt_round_trip")
            print("Checking integration against HA Core 2026.11.2…", flush=True)
            docker(
                "run",
                "--rm",
                "--network",
                "none",
                "--entrypoint",
                "python",
                "--mount",
                f"type=bind,src={test_source},dst=/workspace,readonly",
                args.ha_image,
                "/workspace/scripts/ha_smoke.py",
                timeout=1200,
            )
            record("home_assistant_integration")
        results["passed"] = True
    except Exception as exc:
        results["error"] = str(exc)
        print(f"FAILED: {exc}", file=sys.stderr)
    finally:
        for name in (keyring, broker):
            docker("rm", "-f", name, check=False, timeout=30)
        docker("volume", "rm", volume, check=False, timeout=30)
        docker("network", "rm", network, check=False, timeout=30)
        if context.exists():
            shutil.rmtree(context)
        log.close()
        results["finished_at"] = time.time()
        (results_dir / "containers.json").write_text(json.dumps(results, indent=2))
    print(f"Results: {results_dir / 'containers.json'}")
    raise SystemExit(0 if results["passed"] else 1)


if __name__ == "__main__":
    main()
