"""Install a pinned official CLI into the container's persistent data volume."""

from __future__ import annotations

import fcntl
import hashlib
import os
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

VERSION = "0.2.6"
DISTRIBUTION = f"dd-cli-v{VERSION}-linux-amd64"
URL = f"https://github.com/doordash-oss/doordash-cli/releases/download/v{VERSION}/{DISTRIBUTION}.tar.gz"
# GitHub's upstream release asset digest, not a checksum downloaded beside an archive.
SHA256 = "b6abad40c4881589611d3b87e8f5e68fa5473f12469bd2a9d71db7064c5ff051"
CACHE = Path("/data/cli")
BUNDLED = Path("/opt/dd-cli/dd-cli")
MAX_DOWNLOAD_BYTES = 100_000_000
MAX_EXTRACTED_BYTES = 500_000_000


class DistributionError(Exception):
    """A stable provisioning error without raw URLs, credentials, or command output."""


def _valid_install(directory: Path) -> bool:
    executable = directory / DISTRIBUTION
    try:
        with executable.open("rb") as binary:
            return (
                binary.read(4) == b"\x7fELF"
                and os.access(executable, os.X_OK)
                and (directory / "_internal").is_dir()
                and (directory / ".archive-sha256").read_text().strip() == SHA256
            )
    except OSError:
        return False


def install_archive(archive: Path, cache: Path = CACHE) -> Path:
    """Verify before extracting; publish a complete installation atomically."""
    with archive.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    if digest != SHA256:
        raise DistributionError("cli_checksum_mismatch")
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix="extract-", dir=cache) as temporary:
        staging = Path(temporary)
        try:
            with tarfile.open(archive, "r:gz") as package:
                members = package.getmembers()
                if sum(member.size for member in members) > MAX_EXTRACTED_BYTES:
                    raise DistributionError("cli_archive_too_large")
                package.extractall(staging, members=members, filter="data")
            candidates = [path for path in staging.rglob(DISTRIBUTION) if path.is_file()]
            if len(candidates) != 1:
                raise DistributionError("cli_archive_layout")
            executable = candidates[0]
            directory = executable.parent
            if not (directory / "_internal").is_dir():
                raise DistributionError("cli_archive_layout")
            for name in ("LICENSE.txt", "THIRD_PARTY_NOTICES.txt"):
                if not (directory / name).is_file():
                    raise DistributionError("cli_archive_layout")
            executable.chmod(executable.stat().st_mode | 0o500)
            (directory / ".archive-sha256").write_text(SHA256)
            if not _valid_install(directory):
                raise DistributionError("cli_archive_layout")
            destination = cache / DISTRIBUTION
            if destination.exists():
                # Only this exact versioned directory is managed by the installer.
                shutil.rmtree(destination)
            directory.replace(destination)
        except (tarfile.TarError, OSError, ValueError) as exc:
            raise DistributionError("cli_install_failed") from exc
    return destination / DISTRIBUTION


def ensure_cli(cache: Path = CACHE) -> Path:
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (cache / ".install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        installation = cache / DISTRIBUTION
        if _valid_install(installation):
            return installation / DISTRIBUTION
        print(f"Downloading official dd-cli v{VERSION} for this installation…", file=sys.stderr)
        with tempfile.TemporaryDirectory(prefix="download-", dir=cache) as temporary:
            archive = Path(temporary) / "cli.tar.gz"
            try:
                request = Request(URL, headers={"User-Agent": "doordash-hass-cli-installer"})
                with urlopen(request, timeout=60) as response, archive.open("wb") as file:
                    total = 0
                    while chunk := response.read(1024 * 1024):
                        total += len(chunk)
                        if total > MAX_DOWNLOAD_BYTES:
                            raise DistributionError("cli_download_too_large")
                        file.write(chunk)
            except OSError as exc:
                raise DistributionError("cli_download_failed") from exc
            return install_archive(archive, cache)


def resolve_cli() -> Path:
    return BUNDLED if BUNDLED.is_file() else ensure_cli()


def main():
    try:
        executable = resolve_cli()
    except (DistributionError, OSError) as exc:
        code = str(exc) if isinstance(exc, DistributionError) else "cli_cache_unavailable"
        print(f"dd-cli setup failed: {code}", file=sys.stderr)
        raise SystemExit(1) from None
    os.execv(str(executable), [str(executable), *sys.argv[1:]])


if __name__ == "__main__":
    main()
