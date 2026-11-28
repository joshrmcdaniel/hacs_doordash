#!/usr/bin/env python3
"""Check the public image's first-use CLI download and offline cached reuse."""

import argparse
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
PROBE = """
import subprocess
from pathlib import Path
from doordash_hass.container import prepare_directories
from doordash_hass.cli_distribution import VERSION, resolve_cli
prepare_directories()
executable = resolve_cli()
assert str(executable).startswith('/data/cli/'), executable
assert not Path('/opt/dd-cli/dd-cli').exists(), 'Upstream binary was baked into public image'
result = subprocess.run([str(executable), '--version'], capture_output=True, text=True, timeout=20)
assert result.returncode == 0 and VERSION in result.stdout, 'CLI version check failed'
print('PASS: official CLI version and persistent data path')
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default="doordash-hass:ghcr-check")
    parser.add_argument("--skip-build", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    results = ROOT / ".test-results"
    results.mkdir(exist_ok=True, mode=0o700)
    volume = f"dd-download-test-{uuid4().hex[:10]}"
    log_path = results / "public-image.log"
    with log_path.open("w") as log:

        def docker(*arguments, timeout=600):
            result = subprocess.run(
                ["docker", *arguments], cwd=ROOT, capture_output=True, text=True, timeout=timeout
            )
            log.write(result.stdout + result.stderr)
            log.flush()
            if result.returncode:
                raise RuntimeError(f"docker {arguments[0]} failed; see {log_path}")

        try:
            if not args.skip_build:
                print("Building public image from the repository…", flush=True)
                docker("build", "--target", "runtime", "-t", args.image, ".", timeout=1200)
            docker("volume", "create", volume)
            common = [
                "run",
                "--rm",
                "--mount",
                f"type=volume,src={volume},dst=/data",
                "--entrypoint",
                "python",
            ]
            docker(*common, args.image, "-c", PROBE)
            print("PASS: first-use download, pinned checksum and real CLI startup", flush=True)
            docker(*common, "--network", "none", args.image, "-c", PROBE)
            print("PASS: cached CLI works offline after container recreation", flush=True)
        finally:
            subprocess.run(["docker", "volume", "rm", volume], stdout=log, stderr=log, timeout=30)
    print(f"Results: {log_path}")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from None
