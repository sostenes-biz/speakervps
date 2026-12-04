#!/usr/bin/env python3
"""Mede o tempo de transcrição do seu servidor speakervps com os SEUS áudios.

Uso:
    SPEAKERVPS_URL=https://SEU_DOMINIO SPEAKERVPS_API_KEY=sua_chave \
        python3 scripts/bench.py audio1.ogg audio2.mp3 [--language pt] [--runs 3]

Só usa a biblioteca padrão do Python. Para cada arquivo, mostra a duração do
áudio (via ffprobe, se existir), o tempo de resposta e o "fator de tempo real"
(RTF = tempo de processamento / duração do áudio; abaixo de 1 é mais rápido que
o tempo real). O áudio é enviado ao SEU servidor e a saída mostra só números.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import shutil
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid


def audio_seconds(path: str) -> float | None:
    if not shutil.which("ffprobe"):
        return None
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
        capture_output=True, text=True,
    ).stdout.strip()
    try:
        return float(out)
    except ValueError:
        return None


def transcribe(url: str, key: str, path: str, language: str | None) -> float:
    boundary = uuid.uuid4().hex
    mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
    parts = [("model", "whisper-1"), ("response_format", "json")]
    if language:
        parts.append(("language", language))
    body = b""
    for name, value in parts:
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
    with open(path, "rb") as f:
        data = f.read()
    body += (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{os.path.basename(path)}"\r\n'
        f"Content-Type: {mime}\r\n\r\n"
    ).encode() + data + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        url.rstrip("/") + "/v1/audio/transcriptions",
        data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    started = time.monotonic()
    with urllib.request.urlopen(req, timeout=600) as resp:
        json.load(resp)
    return time.monotonic() - started


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--language", default=None)
    ap.add_argument("--runs", type=int, default=3)
    args = ap.parse_args()
    url, key = os.getenv("SPEAKERVPS_URL"), os.getenv("SPEAKERVPS_API_KEY")
    if not url or not key:
        sys.exit("Defina SPEAKERVPS_URL e SPEAKERVPS_API_KEY.")

    total_audio = total_time = 0.0
    print(f"{'arquivo':32} {'áudio':>8} {'tempo (mediana)':>16} {'RTF':>6}")
    for path in args.files:
        dur = audio_seconds(path)
        times = []
        for _ in range(args.runs):
            try:
                times.append(transcribe(url, key, path, args.language))
            except urllib.error.HTTPError as e:
                sys.exit(f"{path}: HTTP {e.code}")
        med = statistics.median(times)
        rtf = f"{med / dur:.2f}" if dur else "n/d"
        print(f"{os.path.basename(path)[:32]:32} {f'{dur:.1f}s' if dur else 'n/d':>8} {med:>15.1f}s {rtf:>6}")
        if dur:
            total_audio += dur
            total_time += med
    if total_audio:
        print(f"\nTotal: {total_audio:.0f}s de áudio em {total_time:.0f}s (RTF {total_time / total_audio:.2f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
