import hashlib
import os
from types import SimpleNamespace

os.environ["SKIP_MODEL_LOAD"] = "1"

import pytest
from fastapi.testclient import TestClient

from app import main

KEY = "spk_test"


class FakeModel:
    def transcribe(self, path, **kwargs):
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
    with TestClient(main.app) as c:
        main.state.model = FakeModel()
        yield c


def post(c, key=KEY, **data):
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return c.post(
        "/v1/audio/transcriptions",
        headers=headers,
        files={"file": ("a.ogg", b"x" * 200, "audio/ogg")},
        data={"model": "voice-asr", **data},
    )


def test_rejects_missing_and_wrong_key(client):
    assert post(client, key=None).status_code == 401
    r = post(client, key="nope")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "invalid_api_key"


def test_json(client):
    r = post(client)
    assert r.status_code == 200
    assert r.json() == {"text": "Olá mundo tudo bem?"}


def test_verbose_json(client):
    body = post(client, response_format="verbose_json", language="pt").json()
    assert body["language"] == "pt"
    assert body["duration"] == 3.0
    assert len(body["segments"]) == 2


def test_text_srt_vtt(client):
    assert post(client, response_format="text").text == "Olá mundo tudo bem?"
    assert "00:00:01,500 --> 00:00:03,000" in post(client, response_format="srt").text
    assert post(client, response_format="vtt").text.startswith("WEBVTT")


def test_bad_format_and_empty_file(client):
    assert post(client, response_format="xml").status_code == 400
    r = client.post(
        "/v1/audio/transcriptions",
        headers={"Authorization": f"Bearer {KEY}"},
        files={"file": ("a.ogg", b"", "audio/ogg")},
        data={"model": "voice-asr"},
    )
    assert r.status_code == 400


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"
