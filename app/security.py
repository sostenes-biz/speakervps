"""Request gate that runs before any request body is read.

FastAPI parses multipart bodies before running dependencies, so checking the
API key in a dependency would let unauthenticated clients upload (and spool to
disk) arbitrarily large files first. This ASGI middleware:

- answers unknown routes with 404,
- authenticates API requests from headers alone,
- caps request bodies (large for the transcription API, small for the console),
- adds security headers to HTML responses.
"""

from __future__ import annotations

import json
import logging

log = logging.getLogger("speakervps")

TRANSCRIBE_PATH = "/v1/audio/transcriptions"
HEALTH_PATH = "/health"
WEB_MAX_BODY = 64 * 1024

CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
)
WEB_HEADERS = [
    (b"content-security-policy", CSP.encode()),
    (b"x-frame-options", b"DENY"),
    # not "no-referrer": with it, browsers send "Origin: null" on form POSTs and the
    # console origin check rejects every login
    (b"referrer-policy", b"same-origin"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
    (b"x-content-type-options", b"nosniff"),
    (b"strict-transport-security", b"max-age=31536000"),
]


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


def route_kind(method: str, path: str) -> str | None:
    if method == "POST" and path == TRANSCRIBE_PATH:
        return "api"
    if method == "GET" and path == HEALTH_PATH:
        return "health"
    if method == "GET" and (path == "/" or path.startswith("/static/")):
        return "web"
    if method in ("GET", "POST") and (path == "/console" or path.startswith("/console/")):
        return "console"
    return None


class RequestGate:
    def __init__(self, app, key_cache, max_body_bytes: int):
        self.app = app
        self.key_cache = key_cache
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        kind = route_kind(scope["method"], scope["path"])
        if kind is None:
            return await _send_error(send, 404, "Not found", "not_found")
        if kind == "health":
            return await self.app(scope, receive, send)

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        limit = WEB_MAX_BODY
        client = None
        if kind == "api":
            scheme, _, token = headers.get("authorization", "").partition(" ")
            if scheme.lower() != "bearer" or not token.strip():
                return await _send_error(send, 401, "Missing bearer API key", "invalid_api_key")
            client = self.key_cache.lookup(token.strip())
            if client is None:
                return await _send_error(send, 401, "Invalid API key", "invalid_api_key")
            limit = self.max_body_bytes
            scope = {**scope, "speakervps.client": client}

        length = headers.get("content-length")
        if length is not None:
            if not length.isdigit():
                return await _send_error(send, 400, "Invalid Content-Length", "invalid_request_error")
            if int(length) > limit:
                return await _send_error(send, 413, "Request body too large", "file_too_large")

        received = 0
        exceeded = False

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
            if exceeded:
                return
            if message["type"] == "http.response.start" and kind in ("web", "console"):
                extra = list(WEB_HEADERS)
                if kind == "console":
                    extra.append((b"cache-control", b"no-store"))
                existing = {k.lower() for k, _ in message.get("headers", [])}
                message = {
                    **message,
                    "headers": list(message.get("headers", [])) + [(k, v) for k, v in extra if k not in existing],
                }
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except BodyTooLarge:
            pass
        if exceeded:
            log.warning("client=%s body exceeded %d bytes", getattr(client, "name", "-"), limit)
            await _send_error(send, 413, "Request body too large", "file_too_large")
