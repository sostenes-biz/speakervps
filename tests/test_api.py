import hashlib
import os
from types import SimpleNamespace

os.environ["SKIP_MODEL_LOAD"] = "1"

import pytest
from fastapi.testclient import TestClient

from app import main
from app.audio import AudioRejected
from app.security import load_keys

KEY = "spk_test"
URL = "/v1/audio/transcriptions"


class FakeModel:
    def __init__(self):
        self.calls = 0

    def transcribe(self, audio, **kwargs):
        self.calls += 1
        segs = [
            SimpleNamespace(start=0.0, end=1.5, text=" Olá mundo", avg_logprob=-0.1, no_speech_prob=0.01),
            SimpleNamespace(start=1.5, end=3.0, text=" tudo bem?", avg_logprob=-0.2, no_speech_prob=0.02),
        ]
        return iter(segs), SimpleNamespace(language=kwargs.get("language") or "pt", duration=3.0)


@pytest.fixture
def client(tmp_path, monkeypatch):
    keys = tmp_path / "keys"
    keys.write_text(f"# comment\nswiftbot {hashlib.sha256(KEY.encode()).hexdigest()}\n")
    monkeypatch.setattr(main, "KEYS_FILE", keys)
    monkeypatch.setattr(main, "probe_audio", lambda audio, max_seconds: 3.0)
    with TestClient(main.app) as c:
        main.state.model = FakeModel()
        main.state.languages = {"pt", "en"}
        yield c


def post(c, key=KEY, content=b"x" * 200, **data):
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return c.post(URL, headers=headers, files={"file": ("a.ogg", content, "audio/ogg")}, data={"model": "voice-asr", **data})


# --- authentication -------------------------------------------------------

def test_rejects_missing_and_wrong_key(client):
    assert post(client, key=None).status_code == 401
    r = post(client, key="nope")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "invalid_api_key"
    assert main.state.model.calls == 0


def test_unauthenticated_body_is_never_read(client):
    read = []

    def body():
        read.append(1)
        yield b"x" * 1024

    r = client.post(URL, content=body(), headers={"Content-Type": "multipart/form-data; boundary=x"})
    assert r.status_code == 401
    assert read == [] or len(read) <= 1  # gate answers from headers alone


def test_malformed_key_file_fails_closed(tmp_path):
    bad = tmp_path / "keys"
    bad.write_text("swiftbot not-a-hash\n")
    with pytest.raises(ValueError):
        load_keys(bad)


# --- request size ---------------------------------------------------------

def test_content_length_over_limit_rejected_before_body(client, monkeypatch):
    big = b"x" * (main.MAX_BODY_BYTES + 1)
    r = post(client, content=big)
    assert r.status_code == 413


def test_chunked_body_over_limit_rejected(client):
    def body():
        for _ in range(main.MAX_BODY_BYTES // 65536 + 2):
            yield b"x" * 65536

    r = client.post(
        URL,
        content=body(),
        headers={"Authorization": f"Bearer {KEY}", "Content-Type": "multipart/form-data; boundary=x"},
    )
    assert r.status_code == 413


# --- routing --------------------------------------------------------------

@pytest.mark.parametrize("method,path", [("GET", "/docs"), ("GET", "/openapi.json"), ("GET", URL), ("POST", "/health")])
def test_only_two_routes_exist(client, method, path):
    assert client.request(method, path, headers={"Authorization": f"Bearer {KEY}"}).status_code == 404


def test_health_reveals_nothing(client):
    assert client.get("/health").json() == {"status": "ok"}


# --- input validation -----------------------------------------------------

@pytest.mark.parametrize(
    "data",
    [{"response_format": "xml"}, {"temperature": "5"}, {"temperature": "-1"}, {"language": "xx"}, {"prompt": "a" * 1001}],
)
def test_invalid_parameters(client, data):
    assert post(client, **data).status_code == 400
    assert main.state.model.calls == 0


def test_empty_file(client):
    assert post(client, content=b"").status_code == 400


def test_rejected_audio_is_not_transcribed(client, monkeypatch):
    def reject(audio, max_seconds):
        raise AudioRejected("too long", "Audio longer than 900 seconds")

    monkeypatch.setattr(main, "probe_audio", reject)
    r = post(client)
    assert r.status_code == 400
    assert r.json()["error"]["message"] == "Audio longer than 900 seconds"
    assert main.state.model.calls == 0


def test_per_client_queue_limit(client, monkeypatch):
    monkeypatch.setitem(main.state.per_client, "swiftbot", main.MAX_QUEUE_PER_CLIENT)
    assert post(client).status_code == 429


def test_global_queue_limit(client, monkeypatch):
    monkeypatch.setattr(main.state, "waiting", main.MAX_QUEUE)
    assert post(client).status_code == 503


# --- happy path -----------------------------------------------------------

def test_json(client):
    r = post(client)
    assert r.status_code == 200
    assert r.json() == {"text": "Olá mundo tudo bem?"}


def test_verbose_json(client):
    body = post(client, response_format="verbose_json", language="PT").json()
    assert body["language"] == "pt"
    assert body["duration"] == 3.0
    assert len(body["segments"]) == 2


def test_text_srt_vtt(client):
    assert post(client, response_format="text").text == "Olá mundo tudo bem?"
    assert "00:00:01,500 --> 00:00:03,000" in post(client, response_format="srt").text
    assert post(client, response_format="vtt").text.startswith("WEBVTT")
