"""API key generation, in-memory lookup cache and usage recording."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from dataclasses import dataclass

from app import db

KEY_PREFIX = "spk_"


@dataclass(frozen=True)
class KeyRef:
    id: int
    name: str


def hash_key(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class KeyCache:
    """Active key hashes held in memory; reloaded whenever keys change."""

    # Keys can change outside this process (CLI, scripts, another worker), so the
    # cache is also refreshed periodically, and at most every MISS_RELOAD seconds
    # when an unknown key shows up.
    TTL = 15.0
    MISS_RELOAD = 2.0

    def __init__(self):
        self._keys: dict[str, KeyRef] = {}
        self._lock = threading.Lock()
        self._loaded_at = 0.0
        self._miss_reload_at = 0.0

    def reload(self) -> None:
        with db.read() as conn:
            rows = conn.execute("SELECT id, name, key_hash FROM api_keys WHERE revoked_at IS NULL").fetchall()
        keys = {r["key_hash"]: KeyRef(r["id"], r["name"]) for r in rows}
        with self._lock:
            self._keys = keys
            self._loaded_at = time.monotonic()

    def _find(self, digest: str) -> KeyRef | None:
        with self._lock:
            items = list(self._keys.items())
        found = None
        for known, ref in items:  # constant-time compare against every key
            if hmac.compare_digest(known, digest):
                found = ref
        return found

    def lookup(self, token: str) -> KeyRef | None:
        digest = hash_key(token)
        now = time.monotonic()
        if now - self._loaded_at > self.TTL:
            self.reload()
        found = self._find(digest)
        if found is None and now - self._miss_reload_at > self.MISS_RELOAD:
            self._miss_reload_at = now
            self.reload()
            found = self._find(digest)
        return found

    def __len__(self):
        return len(self._keys)


cache = KeyCache()


def create_key(name: str, actor: str, ip: str | None) -> tuple[str, int]:
    token = KEY_PREFIX + secrets.token_hex(24)
    with db.tx() as conn:
        cur = conn.execute(
            "INSERT INTO api_keys (name, prefix, last4, key_hash, created_at) VALUES (?, ?, ?, ?, ?)",
            (name, token[:8], token[-4:], hash_key(token), time.time()),
        )
        key_id = cur.lastrowid
        db.audit(conn, "key.create", actor, f"id={key_id} name={name}", ip)
    cache.reload()
    return token, key_id


def revoke_key(key_id: int, actor: str, ip: str | None) -> bool:
    with db.tx() as conn:
        cur = conn.execute(
            "UPDATE api_keys SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL", (time.time(), key_id)
        )
        if cur.rowcount:
            db.audit(conn, "key.revoke", actor, f"id={key_id}", ip)
    cache.reload()
    return bool(cur.rowcount)


def rename_key(key_id: int, name: str, actor: str, ip: str | None) -> bool:
    with db.tx() as conn:
        cur = conn.execute("UPDATE api_keys SET name = ? WHERE id = ?", (name, key_id))
        if cur.rowcount:
            db.audit(conn, "key.rename", actor, f"id={key_id} name={name}", ip)
    cache.reload()
    return bool(cur.rowcount)


def record_usage(key_id: int, status: int, audio_seconds: float = 0.0, size: int = 0, processing: float = 0.0):
    now = time.time()
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO usage (key_id, ts, status, audio_seconds, bytes, processing_seconds) VALUES (?, ?, ?, ?, ?, ?)",
            (key_id, now, status, audio_seconds, size, processing),
        )
        conn.execute("UPDATE api_keys SET last_used_at = ? WHERE id = ?", (now, key_id))
