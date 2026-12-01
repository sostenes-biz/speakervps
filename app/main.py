"""speakervps — OpenAI-compatible speech-to-text API backed by faster-whisper."""

from __future__ import annotations

import asyncio
import logging
import mimetypes
import os
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.audio import AudioRejected, probe_audio
from app.formats import to_srt, to_vtt
from app import auth, db, keys, web
from app.security import RequestGate

mimetypes.add_type("font/woff2", ".woff2")

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("speakervps")

MODEL_NAME = os.getenv("WHISPER_MODEL", "small")
MODEL_REVISION = os.getenv("WHISPER_MODEL_REVISION") or None
COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
CPU_THREADS = int(os.getenv("WHISPER_CPU_THREADS", "3"))
BEAM_SIZE = int(os.getenv("WHISPER_BEAM_SIZE", "5"))
DEFAULT_LANGUAGE = os.getenv("DEFAULT_LANGUAGE") or None
MAX_CONCURRENT = int(os.getenv("MAX_CONCURRENT", "1"))
MAX_QUEUE = int(os.getenv("MAX_QUEUE", "20"))
MAX_QUEUE_PER_CLIENT = int(os.getenv("MAX_QUEUE_PER_CLIENT", "10"))
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "25"))
MAX_AUDIO_SECONDS = int(os.getenv("MAX_AUDIO_SECONDS", "900"))
MAX_PROMPT_CHARS = 1000

RESPONSE_FORMATS = {"json", "text", "verbose_json", "srt", "vtt"}
# multipart framing overhead on top of the file itself
MAX_BODY_BYTES = MAX_UPLOAD_MB * 1024 * 1024 + 64 * 1024


class State:
    model = None
    languages: set[str] = set()
    semaphore: asyncio.Semaphore
    waiting = 0
    per_client: dict[int, int] = defaultdict(int)


state = State()


def load_model():
    from faster_whisper import WhisperModel

    started = time.monotonic()
    model = WhisperModel(
        MODEL_NAME, device="cpu", compute_type=COMPUTE_TYPE, cpu_threads=CPU_THREADS, revision=MODEL_REVISION
    )
    log.info("model %s (%s) loaded in %.1fs", MODEL_NAME, COMPUTE_TYPE, time.monotonic() - started)
    return model


def known_languages() -> set[str]:
    try:
        from faster_whisper.tokenizer import _LANGUAGE_CODES

        return set(_LANGUAGE_CODES)
    except ImportError:
        return set()


def valid_language(code: str) -> bool:
    return code in state.languages  # empty set (faster-whisper missing) rejects every code


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init()
    message = auth.bootstrap_admin()
    if message:
        log.warning(message)
    keys.cache.reload()
    log.info("loaded %d active API key(s)", len(keys.cache))
    state.languages = known_languages()
    state.semaphore = asyncio.Semaphore(MAX_CONCURRENT)
    if os.getenv("SKIP_MODEL_LOAD") != "1":
        state.model = await run_in_threadpool(load_model)
    yield


app = FastAPI(title="speakervps", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(RequestGate, key_cache=keys.cache, max_body_bytes=MAX_BODY_BYTES)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
app.include_router(web.router)


@app.exception_handler(web.Redirect)
async def web_redirect(_: Request, exc: web.Redirect):
    return RedirectResponse(exc.url, status_code=303)


@app.exception_handler(web.Forbidden)
async def web_forbidden(_: Request, exc: web.Forbidden):
    return PlainTextResponse("Forbidden", status_code=403)


def error(status: int, message: str, code: str) -> HTTPException:
    return HTTPException(status, detail={"error": {"message": message, "type": code, "code": code}})


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException):
    detail = exc.detail if isinstance(exc.detail, dict) else {"error": {"message": "Bad request"}}
    return JSONResponse(detail, status_code=exc.status_code)


@app.get("/health")
async def health():
    if state.model is None and os.getenv("SKIP_MODEL_LOAD") != "1":
        return JSONResponse({"status": "loading"}, status_code=503)
    return {"status": "ok"}


def transcribe(audio, language: str | None, prompt: str | None, temperature: float):
    segments, info = state.model.transcribe(
        audio,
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
    request: Request,
    file: UploadFile = File(...),
    model: str = Form("whisper-1"),  # accepted for OpenAI compatibility; the server picks the model
    language: str | None = Form(None),
    prompt: str | None = Form(None),
    response_format: str = Form("json"),
    temperature: float = Form(0.0),
):
    client: keys.KeyRef = request.scope["speakervps.client"]
    try:
        return await _transcribe_request(client, file, language, prompt, response_format, temperature)
    except HTTPException as exc:
        await run_in_threadpool(keys.record_usage, client.id, exc.status_code)
        raise


async def _transcribe_request(client, file, language, prompt, response_format, temperature):
    if response_format not in RESPONSE_FORMATS:
        raise error(400, f"response_format must be one of {sorted(RESPONSE_FORMATS)}", "invalid_request_error")
    if not 0.0 <= temperature <= 1.0:
        raise error(400, "temperature must be between 0 and 1", "invalid_request_error")
    if prompt and len(prompt) > MAX_PROMPT_CHARS:
        raise error(400, f"prompt must be at most {MAX_PROMPT_CHARS} characters", "invalid_request_error")
    language = (language or DEFAULT_LANGUAGE or "").strip().lower() or None
    if language and not valid_language(language):
        raise error(400, "Unsupported language code", "invalid_request_error")

    audio = file.file
    audio.seek(0, os.SEEK_END)
    size = audio.tell()
    audio.seek(0)
    if size == 0:
        raise error(400, "Empty file", "invalid_request_error")
    if size > MAX_UPLOAD_MB * 1024 * 1024:
        raise error(413, f"File larger than {MAX_UPLOAD_MB} MB", "file_too_large")

    try:
        duration = await run_in_threadpool(probe_audio, audio, MAX_AUDIO_SECONDS)
    except AudioRejected as exc:
        log.info("client=%s rejected audio: %s", client.name, exc.reason)
        raise error(400, exc.public_message, "invalid_audio")
    audio.seek(0)

    if state.waiting >= MAX_QUEUE:
        raise error(503, "Server busy, try again later", "server_busy")
    if state.per_client[client.id] >= MAX_QUEUE_PER_CLIENT:
        raise error(429, "Too many concurrent requests for this API key", "rate_limit_exceeded")

    state.waiting += 1
    state.per_client[client.id] += 1
    try:
        async with state.semaphore:
            started = time.monotonic()
            try:
                segments, info = await run_in_threadpool(transcribe, audio, language, prompt, temperature)
            except Exception as exc:
                log.warning("client=%s transcription failed: %s", client.name, type(exc).__name__)
                raise error(400, "Could not decode or transcribe the audio file", "invalid_audio")
    finally:
        state.waiting -= 1
        state.per_client[client.id] -= 1

    elapsed = time.monotonic() - started
    text = " ".join(s["text"] for s in segments).strip()
    log.info(
        "client=%s bytes=%d audio=%.1fs took=%.1fs lang=%s format=%s",
        client.name, size, duration, elapsed, info.language, response_format,
    )
    await run_in_threadpool(keys.record_usage, client.id, 200, duration, size, elapsed)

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
