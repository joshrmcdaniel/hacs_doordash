#!/usr/bin/env python3
"""Build an explicit, secret-free Docker or local HA app context."""

import argparse
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def prepare(cli_dir: Path, destination: Path, app=False):
    cli_dir = cli_dir.resolve()
    if not (cli_dir / "_internal").is_dir():
        raise ValueError("Point --cli-dir at the full extracted official Linux amd64 distribution")
    candidates = [
        path
        for path in cli_dir.iterdir()
        if path.is_file() and path.name.startswith("dd-cli") and path.read_bytes()[:4] == b"\x7fELF"
    ]
    if len(candidates) != 1:
        raise ValueError("Expected one official dd-cli ELF executable")
    # Never delete/reuse an arbitrary user directory or accidentally bundle local secrets.
    destination.mkdir(parents=True, exist_ok=False)
    for name in ("Dockerfile", ".dockerignore", "pyproject.toml"):
        shutil.copy2(ROOT / name, destination / name)
    shutil.copytree(
        ROOT / "doordash_hass",
        destination / "doordash_hass",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    (destination / "scripts").mkdir()
    shutil.copy2(ROOT / "scripts/auth_probe.py", destination / "scripts/auth_probe.py")
    (destination / "container").mkdir()
    shutil.copy2(ROOT / "container/dd-cli", destination / "container/dd-cli")
    vendor = destination / "vendor/dd-cli"
    shutil.copytree(cli_dir, vendor, symlinks=False)
    if candidates[0].name != "dd-cli":
        (vendor / candidates[0].name).rename(vendor / "dd-cli")
    with (destination / "Dockerfile").open("a") as file:
        file.write("\nFROM bundled AS local\n")
        if app:
            file.write('\nCMD ["--app"]\n')
    if app:
        # A generated local app must build its bundled image instead of pulling GHCR.
        config = (ROOT / "addon/config.yaml").read_text()
        (destination / "config.yaml").write_text(
            "\n".join(line for line in config.splitlines() if not line.startswith("image:")) + "\n"
        )
    print(f"Prepared {'HA local app' if app else 'Docker'} context: {destination}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "build/container")
    parser.add_argument("--app", action="store_true")
    args = parser.parse_args()
    prepare(args.cli_dir, args.output, args.app)


if __name__ == "__main__":
    main()
