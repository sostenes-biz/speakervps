<div align="center">

# 🎙️ speakervps

**Self-hosted Whisper speech-to-text on a regular VPS. CPU only, no GPU, no per-minute fees.**

An OpenAI-compatible API (`/v1/audio/transcriptions`) with a web console to manage API keys and usage. One-command install.

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.12-blue.svg)
![Docker](https://img.shields.io/badge/docker-compose-2496ED.svg)
![CPU only](https://img.shields.io/badge/hardware-CPU%20only-orange.svg)
[![Site](https://img.shields.io/badge/site-speakervps.sostenes.biz-black.svg)](https://speakervps.sostenes.biz)

**[🌐 See it running](https://speakervps.sostenes.biz)**

[Português](README.md)

</div>

---

## Who it's for

Developers and business owners who need audio transcription and want to **test cheaply**, don't have (or don't want) a paid API, need audio to **stay on their own server**, or want **one API key per app** with separate usage. A free contribution to the community.

## Features

- **OpenAI-compatible:** use the official SDK or `curl`, just change `baseURL` and the key.
- **Local Whisper:** [faster-whisper](https://github.com/SYSTRAN/faster-whisper) on CPU with `int8` quantization. The model downloads itself on first start.
- **Web console:** create, rename and revoke keys; see minutes transcribed, requests, errors and average time per key and period.
- **Queue and limits:** concurrency, global and per-key queue, max file size and duration.
- **Secure by default:** automatic HTTPS, mandatory 2FA on the console, unprivileged read-only container, audio and text never logged.

Response formats: `json`, `text`, `verbose_json`, `srt`, `vtt`. Accepts ogg/opus (WhatsApp voice notes), mp3, m4a, wav, webm, flac, aac, amr.

## Quick start

Requirements: a Linux VPS with Docker and Docker Compose v2, a domain whose A/AAAA record points to it, and ports 80/443 free (or an existing Traefik). The `small` model needs about 500 MB of disk and ~700 MB of RAM.

```bash
git clone https://github.com/sostenes-biz/speakervps.git
cd speakervps
./install.sh
```

The installer asks for the domain, install directory and admin user, picks the reverse proxy (bundled **Caddy** with automatic HTTPS, or your existing **Traefik**), generates `.env` and secrets, starts the service and prints the first-login credentials.

Non-interactive:

```bash
./install.sh --domain stt.example.com --dir /opt/speakervps --admin admin --proxy caddy --yes
```

Then open `https://YOUR_DOMAIN/console`, set a new password, enable 2FA, create an API key (shown **only once**) and check `curl https://YOUR_DOMAIN/health`.

## Using the API

```bash
curl https://YOUR_DOMAIN/v1/audio/transcriptions \
  -H "Authorization: Bearer $SPEAKERVPS_API_KEY" \
  -F file=@audio.ogg -F model=whisper-1 -F language=en -F response_format=text
```

```python
from openai import OpenAI

client = OpenAI(base_url="https://YOUR_DOMAIN/v1", api_key="YOUR_KEY")
with open("audio.ogg", "rb") as f:
    print(client.audio.transcriptions.create(model="whisper-1", file=f).text)
```

Multipart parameters: `file` (required, up to 25 MB / 15 min by default), `model` (accepted for compatibility, the server picks the model), `language`, `prompt` (≤ 1000 chars), `temperature` (0–1), `response_format`.

Errors use the OpenAI shape `{"error": {"message", "type", "code"}}`: `400` invalid audio or parameter, `401` bad key, `413` file too large, `429` too many concurrent requests for the key, `503` queue full or model still loading.

## Configuration

Edit `.env`, then run `docker compose up -d`.

| Variable | Default | Description |
|---|---|---|
| `WHISPER_MODEL` | `small` | `tiny`, `base`, `small`, `medium`, `large-v3-turbo`, `large-v3` |
| `WHISPER_MODEL_REVISION` | pinned commit | Hugging Face revision. **Clear it when changing model** |
| `WHISPER_COMPUTE_TYPE` | `int8` | Best option on CPU |
| `WHISPER_CPU_THREADS` | `3` | Threads per transcription |
| `DEFAULT_LANGUAGE` | `pt` | Used when the client sends no `language`; empty = auto-detect |
| `MAX_CONCURRENT` | `1` | Simultaneous transcriptions |
| `MAX_QUEUE` / `MAX_QUEUE_PER_CLIENT` | `20` / `10` | Waiting requests before 503 / per key before 429 |
| `MAX_UPLOAD_MB` / `MAX_AUDIO_SECONDS` | `25` / `900` | File size and duration limits |
| `CPU_LIMIT` / `MEMORY_LIMIT` | `3` / `2G` | Container limits |

Bigger models are more accurate but slower and use more RAM. Speed depends on your CPU, so measure with your own audio.

## Update, migrate, recover

- Update: `git pull && docker compose up -d --build`
- Migrate: copy `.env`, `secrets/app_secret` and the `<project>_data` volume. Back up `secrets/app_secret`; without it 2FA must be re-enrolled.
- Locked out: `docker compose exec speakervps python -m app.cli reset-admin`

## Security

Designed to face the internet: requests are authenticated from headers before any body is read, keys are stored only as SHA-256, the console uses Argon2id + mandatory TOTP 2FA + lockouts + CSRF + strict CSP, audio is validated by format allowlist and duration without full decoding, and the container runs unprivileged with a read-only filesystem and dropped capabilities. All dependencies and the model revision are pinned. The Portuguese README has the full table and audit commands.

## Development

```bash
pip install -r requirements-dev.txt -c constraints.txt
pytest
```

Tests use a fake model; no Whisper download needed. Issues and PRs are welcome.

## License

[MIT](LICENSE)
