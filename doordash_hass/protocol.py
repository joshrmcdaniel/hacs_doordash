"""Versioned MQTT command envelopes and restart-safe request deduplication."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from time import time
from uuid import UUID

from .cli import CliError
from .tracker import timestamp

MAX_COMMAND_BYTES = 32_768
MAX_RESPONSE_BYTES = 1_000_000


def request_from_payload(payload: bytes, account: str, now: float) -> dict:
    if len(payload) > MAX_COMMAND_BYTES:
        raise CliError("invalid_request")
    try:
        data = json.loads(payload)
        if not isinstance(data, dict) or data.get("schema") != 1 or data.get("account") != account:
            raise ValueError
        UUID(data["request_id"])
        deadline = timestamp(data["expires_at"])
        if not now < deadline <= now + 300:
            raise ValueError
        if data["operation"] not in ("read", "help", "refresh", "configure"):
            raise ValueError
        if not isinstance(data.get("data", {}), dict):
            raise ValueError
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise CliError("invalid_request") from exc
    return data


class Journal:
    """Persist IDs/hashes, not potentially private command results or user prompts.

    A duplicate after a restart returns already_processed. Clients may make a new
    read with a new ID. Same-process duplicates get the cached response in Runtime.
    """

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.touch(mode=0o600, exist_ok=True)
        path.chmod(0o600)
        self.connection = sqlite3.connect(path)
        self.connection.execute(
            "CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, hash TEXT, deadline REAL)"
        )

    def claim(self, request: dict, now: float | None = None) -> bool:
        now = time() if now is None else now
        digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        with self.connection:
            self.connection.execute("DELETE FROM requests WHERE deadline < ?", (now - 300,))
            existing = self.connection.execute(
                "SELECT hash FROM requests WHERE id = ?", (request["request_id"],)
            ).fetchone()
            if existing:
                if existing[0] != digest:
                    raise CliError("request_id_conflict")
                return False
            self.connection.execute(
                "INSERT INTO requests VALUES (?, ?, ?)",
                (request["request_id"], digest, timestamp(request["expires_at"])),
            )
        return True

    def close(self):
        self.connection.close()
