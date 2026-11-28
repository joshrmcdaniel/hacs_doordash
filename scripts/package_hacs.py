#!/usr/bin/env python3
"""Package only the custom integration for manual installation into HA config."""

import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


def main():
    integration = ROOT / "custom_components/doordash"
    manifest = json.loads((integration / "manifest.json").read_text())
    destination = ROOT / "dist" / f"hacs_doordash-{manifest['version']}.zip"
    destination.parent.mkdir(exist_ok=True)
    files = sorted(
        path
        for path in integration.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    )
    with ZipFile(destination, "w", compression=ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(ROOT))
    digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    destination.with_suffix(".zip.sha256").write_text(f"{digest}  {destination.name}\n")
    print(f"Packaged {len(files)} integration files: {destination}")


if __name__ == "__main__":
    main()
