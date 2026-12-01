"""Request gate that runs before any request body is read.

FastAPI parses multipart bodies before running dependencies, so checking the
API key in a dependency would let unauthenticated clients upload (and spool to
disk) arbitrarily large files first. This ASGI middleware rejects unknown
routes, missing/invalid keys and oversized bodies while only headers have
been received, and stops reading a body as soon as it passes the size limit.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
from pathlib import Path

log = logging.getLogger("speakervps")

TRANSCRIBE_PATH = "/v1/audio/transcriptions"
HEALTH_PATH = "/health"
_KEY_LINE = re.compile(r"^([A-Za-z0-9_-]+)\s+([0-9a-f]{64})$")


def load_keys(path: Path) -> dict[str, str]:
    """Read `<client-name> <sha256-hex-of-key>` lines. Returns hash -> client name.

    Raises ValueError on a malformed line so a broken key file fails closed.
    """
    keys: dict[str, str] = {}
    if not path.exists():
        return keys
    for number, raw in enumerate(path.read_text().splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _KEY_LINE.match(line)
        if not match:
            raise ValueError(f"{path}:{number}: expected '<client-name> <64-char sha256 hex>'")
        name, digest = match.groups()
        keys[digest] = name
    return keys


def client_for_token(keys: dict[str, str], token: str) -> str | None:
    digest = hashlib.sha256(token.encode()).hexdigest()
    found = None
    for known, name in keys.items():  # constant-time compare against every key
        if hmac.compare_digest(known, digest):
            found = name
    return found


class BodyTooLarge(Exception):
    pass


async def _send_error(send, status: int, message: str, code: str) -> None:
    body = json.dumps({"error": {"message": message, "type": code, "code": code}}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class RequestGate:
    def __init__(self, app, get_keys, max_body_bytes: int):
        self.app = app
        self.get_keys = get_keys
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        method, path = scope["method"], scope["path"]
        if method == "GET" and path == HEALTH_PATH:
            return await self.app(scope, receive, send)
        if not (method == "POST" and path == TRANSCRIBE_PATH):
            return await _send_error(send, 404, "Not found", "not_found")

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        scheme, _, token = headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return await _send_error(send, 401, "Missing bearer API key", "invalid_api_key")
        client = client_for_token(self.get_keys(), token.strip())
        if client is None:
            return await _send_error(send, 401, "Invalid API key", "invalid_api_key")

        length = headers.get("content-length")
        if length is not None:
            if not length.isdigit():
                return await _send_error(send, 400, "Invalid Content-Length", "invalid_request_error")
            if int(length) > self.max_body_bytes:
                return await _send_error(send, 413, "Request body too large", "file_too_large")

        received = 0
        exceeded = False
        limit = self.max_body_bytes

        async def limited_receive():
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    exceeded = True
                    raise BodyTooLarge
            return message

        async def guarded_send(message):
            # FastAPI turns body-read errors into a generic 400; drop that
            # response so the client gets the 413 below instead.
            if not exceeded:
                await send(message)

        scope = {**scope, "speakervps.client": client}
        try:
            await self.app(scope, limited_receive, guarded_send)
        except BodyTooLarge:
            pass
        if exceeded:
            log.warning("client=%s body exceeded %d bytes", client, limit)
            await _send_error(send, 413, "Request body too large", "file_too_large")
