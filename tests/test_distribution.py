"""Provisioning checks use synthetic archives and never contact DoorDash."""

import hashlib
import importlib.util
import io
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from doordash_hass import cli_distribution as distribution
from doordash_hass import container
from doordash_hass.config import Config

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("bundle", ROOT / "scripts/prepare_bundle.py")
bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bundle)


def make_archive(path, *, extra=None, missing_license=False):
    prefix = distribution.DISTRIBUTION
    contents = {
        f"{prefix}/{prefix}": b"\x7fELFsynthetic-test-executable",
        f"{prefix}/_internal/library": b"synthetic library",
        f"{prefix}/LICENSE.txt": b"synthetic terms",
        f"{prefix}/THIRD_PARTY_NOTICES.txt": b"synthetic notices",
    }
    if missing_license:
        contents.pop(f"{prefix}/LICENSE.txt")
    contents.update(extra or {})
    with tarfile.open(path, "w:gz") as archive:
        for name, body in contents.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(body))
    return hashlib.sha256(path.read_bytes()).hexdigest()


class DistributionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.cache = self.root / "cache"
        self.archive = self.root / "fixture.tar.gz"

    def test_verify_install_then_offline_reuse(self):
        digest = make_archive(self.archive)
        with patch.object(distribution, "SHA256", digest):
            executable = distribution.install_archive(self.archive, self.cache)
            self.assertTrue(os.access(executable, os.X_OK))
            self.assertTrue((executable.parent / "LICENSE.txt").is_file())
            with patch.object(distribution, "urlopen", side_effect=AssertionError("Network used")):
                self.assertEqual(distribution.ensure_cli(self.cache), executable)

    def test_bad_checksum_never_extracts(self):
        make_archive(self.archive, extra={"../outside": b"no"})
        with self.assertRaisesRegex(distribution.DistributionError, "checksum_mismatch"):
            distribution.install_archive(self.archive, self.cache)
        self.assertFalse(self.cache.exists())
        self.assertFalse((self.root / "outside").exists())

    def test_path_escape_rejected_even_with_matching_checksum(self):
        digest = make_archive(self.archive, extra={"../../outside": b"no"})
        with patch.object(distribution, "SHA256", digest):
            with self.assertRaisesRegex(distribution.DistributionError, "install_failed"):
                distribution.install_archive(self.archive, self.cache)
        self.assertFalse((self.root / "outside").exists())
        self.assertFalse((self.cache / distribution.DISTRIBUTION).exists())

    def test_missing_distribution_files_are_rejected(self):
        digest = make_archive(self.archive, missing_license=True)
        with patch.object(distribution, "SHA256", digest):
            with self.assertRaisesRegex(distribution.DistributionError, "archive_layout"):
                distribution.install_archive(self.archive, self.cache)

    def test_first_download_and_limits(self):
        digest = make_archive(self.archive)
        raw = self.archive.read_bytes()
        with patch.object(distribution, "SHA256", digest):
            with patch.object(distribution, "urlopen", return_value=io.BytesIO(raw)) as fetch:
                self.assertTrue(distribution.ensure_cli(self.cache).is_file())
                self.assertEqual(fetch.call_count, 1)
        with patch.object(distribution, "MAX_DOWNLOAD_BYTES", 1):
            with patch.object(distribution, "urlopen", return_value=io.BytesIO(raw)):
                with self.assertRaisesRegex(distribution.DistributionError, "download_too_large"):
                    distribution.ensure_cli(self.root / "second-cache")

    def test_failed_update_preserves_existing_install(self):
        digest = make_archive(self.archive)
        with patch.object(distribution, "SHA256", digest):
            executable = distribution.install_archive(self.archive, self.cache)
            original = executable.read_bytes()
            self.archive.write_bytes(b"corrupt replacement")
            with self.assertRaises(distribution.DistributionError):
                distribution.install_archive(self.archive, self.cache)
            self.assertEqual(executable.read_bytes(), original)

    def test_local_bundle_remains_buildable_without_ghcr(self):
        source = self.root / "official-cli"
        (source / "_internal").mkdir(parents=True)
        (source / distribution.DISTRIBUTION).write_bytes(b"\x7fELFsynthetic")
        destination = self.root / "app"
        bundle.prepare(source, destination, app=True)
        self.assertNotIn("\nimage:", (destination / "config.yaml").read_text())
        dockerfile = (destination / "Dockerfile").read_text()
        self.assertIn('FROM bundled AS local\n\nCMD ["--app"]', dockerfile)
        self.assertTrue((destination / "container/dd-cli").is_file())
        self.assertTrue((destination / "vendor/dd-cli/dd-cli").is_file())

    def test_supervisor_mode_uses_app_config(self):
        config = Config(host="mqtt", auth_mode="token", token_file="unused")
        runtime = Mock()
        runtime.stop = Mock()
        with (
            patch.dict(os.environ, {"DOORDASH_MODE": "app"}),
            patch("sys.argv", ["doordash-container"]),
            patch.object(container, "load_app_config", return_value=config) as app_config,
            patch.object(container, "load_config", side_effect=AssertionError("TOML used")),
            patch.object(container, "prepare_directories"),
            patch.object(container, "resolve_cli", return_value=Path("/data/cli/checked/dd-cli")),
            patch.object(container, "Runtime", return_value=runtime),
            patch.object(container.signal, "signal"),
            patch.object(container.os, "umask"),
        ):
            container.main()
            app_config.assert_called_once()
            self.assertEqual(config.cli_path, "/data/cli/checked/dd-cli")
            runtime.run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
