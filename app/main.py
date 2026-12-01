"""speakervps — OpenAI-compatible speech-to-text API backed by faster-whisper."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import os
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, PlainTextResponse

from app.formats import to_srt, to_vtt

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("speakervps")

MODEL_NAME = os.getenv("WHISPER_MODEL", "small")
COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
CPU_THREADS = int(os.getenv("WHISPER_CPU_THREADS", "4"))
BEAM_SIZE = int(os.getenv("WHISPER_BEAM_SIZE", "5"))
DEFAULT_LANGUAGE = os.getenv("DEFAULT_LANGUAGE") or None
MAX_CONCURRENT = int(os.getenv("MAX_CONCURRENT", "1"))
MAX_QUEUE = int(os.getenv("MAX_QUEUE", "20"))
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "25"))
KEYS_FILE = Path(os.getenv("KEYS_FILE", "/run/secrets/api_keys"))

RESPONSE_FORMATS = {"json", "text", "verbose_json", "srt", "vtt"}


def load_keys(path: Path) -> dict[str, str]:
    """Read `<client-name> <sha256-hex-of-key>` lines. Returns hash -> client name."""
    keys: dict[str, str] = {}
    if not path.exists():
        return keys
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, digest = line.split()
        keys[digest.lower()] = name
    return keys


class State:
    model = None
    keys: dict[str, str] = {}
    semaphore: asyncio.Semaphore
    waiting = 0


state = State()


def load_model():
    from faster_whisper import WhisperModel

    started = time.monotonic()
    model = WhisperModel(MODEL_NAME, device="cpu", compute_type=COMPUTE_TYPE, cpu_threads=CPU_THREADS)
    log.info("model %s (%s) loaded in %.1fs", MODEL_NAME, COMPUTE_TYPE, time.monotonic() - started)
    return model


@asynccontextmanager
async def lifespan(app: FastAPI):
    state.keys = load_keys(KEYS_FILE)
    if not state.keys:
        log.warning("no API keys loaded from %s; every request will be rejected", KEYS_FILE)
    state.semaphore = asyncio.Semaphore(MAX_CONCURRENT)
    if os.getenv("SKIP_MODEL_LOAD") != "1":
        state.model = await run_in_threadpool(load_model)
    yield


app = FastAPI(title="speakervps", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def error(status: int, message: str, code: str) -> HTTPException:
    return HTTPException(status, detail={"error": {"message": message, "type": code, "code": code}})


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException):
    detail = exc.detail if isinstance(exc.detail, dict) else {"error": {"message": str(exc.detail)}}
    return JSONResponse(detail, status_code=exc.status_code)


def authenticate(request: Request) -> str:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise error(401, "Missing bearer API key", "invalid_api_key")
    digest = hashlib.sha256(token.strip().encode()).hexdigest()
    for known, name in state.keys.items():
        if hmac.compare_digest(known, digest):
            return name
    raise error(401, "Invalid API key", "invalid_api_key")


@app.get("/health")
async def health():
    if state.model is None and os.getenv("SKIP_MODEL_LOAD") != "1":
        return JSONResponse({"status": "loading"}, status_code=503)
    return {"status": "ok", "model": MODEL_NAME, "queue": state.waiting}


def transcribe_file(path: str, language: str | None, prompt: str | None, temperature: float):
    segments, info = state.model.transcribe(
        path,
        language=language,
        initial_prompt=prompt,
        temperature=temperature or [0.0, 0.2, 0.4, 0.6, 0.8, 1.0],
        beam_size=BEAM_SIZE,
        vad_filter=True,
    )
    items = [
        {
            "id": i,
            "start": round(s.start, 2),
            "end": round(s.end, 2),
            "text": s.text.strip(),
            "avg_logprob": s.avg_logprob,
            "no_speech_prob": s.no_speech_prob,
        }
        for i, s in enumerate(segments)
    ]
    return items, info


@app.post("/v1/audio/transcriptions")
async def transcriptions(
    client: str = Depends(authenticate),
    file: UploadFile = File(...),
    model: str = Form("whisper-1"),
    language: str | None = Form(None),
    prompt: str | None = Form(None),
    response_format: str = Form("json"),
    temperature: float = Form(0.0),
):
    if response_format not in RESPONSE_FORMATS:
        raise error(400, f"response_format must be one of {sorted(RESPONSE_FORMATS)}", "invalid_request_error")
    if state.waiting >= MAX_QUEUE:
        raise error(503, "Server busy, try again later", "server_busy")

    suffix = Path(file.filename or "audio").suffix or ".bin"
    limit = MAX_UPLOAD_MB * 1024 * 1024
    with tempfile.NamedTemporaryFile(suffix=suffix) as tmp:
        size = 0
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                raise error(413, f"File larger than {MAX_UPLOAD_MB} MB", "file_too_large")
            tmp.write(chunk)
        tmp.flush()
        if size == 0:
            raise error(400, "Empty file", "invalid_request_error")

        state.waiting += 1
        try:
            async with state.semaphore:
                started = time.monotonic()
                try:
                    segments, info = await run_in_threadpool(
                        transcribe_file, tmp.name, language or DEFAULT_LANGUAGE, prompt, temperature
                    )
                except Exception as exc:  # undecodable audio, etc.
                    log.warning("client=%s transcription failed: %s", client, exc)
                    raise error(400, "Could not decode or transcribe the audio file", "invalid_audio")
        finally:
            state.waiting -= 1

    elapsed = time.monotonic() - started
    text = " ".join(s["text"] for s in segments).strip()
    log.info(
        "client=%s bytes=%d audio=%.1fs took=%.1fs lang=%s format=%s",
        client, size, info.duration, elapsed, info.language, response_format,
    )

    if response_format == "text":
        return PlainTextResponse(text)
    if response_format == "srt":
        return PlainTextResponse(to_srt(segments))
    if response_format == "vtt":
        return PlainTextResponse(to_vtt(segments), media_type="text/vtt")
    if response_format == "verbose_json":
        return {
            "task": "transcribe",
            "language": info.language,
            "duration": round(info.duration, 2),
            "text": text,
            "segments": segments,
        }
    return {"text": text}
