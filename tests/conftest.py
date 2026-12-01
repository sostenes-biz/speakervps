import base64
import os
from types import SimpleNamespace

os.environ["SKIP_MODEL_LOAD"] = "1"

import pytest
from fastapi.testclient import TestClient

from app import db, main, web

ADMIN_USER = "maximo"
ADMIN_PASSWORD = "bootstrap-Pass-123"
ORIGIN = "https://testserver"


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
def app_client(tmp_path, monkeypatch):
    secret = tmp_path / "app_secret"
    secret.write_text(base64.urlsafe_b64encode(os.urandom(32)).decode())
    monkeypatch.setenv("APP_SECRET_FILE", str(secret))
    monkeypatch.setenv("ADMIN_BOOTSTRAP_USER", ADMIN_USER)
    monkeypatch.setenv("ADMIN_BOOTSTRAP_PASSWORD", ADMIN_PASSWORD)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(web, "PUBLIC_ORIGIN", ORIGIN)
    monkeypatch.setattr(main, "probe_audio", lambda audio, max_seconds: 3.0)
    with TestClient(main.app, base_url=ORIGIN, headers={"Origin": ORIGIN}, follow_redirects=False) as c:
        main.state.model = FakeModel()
        main.state.languages = {"pt", "en"}
        main.state.per_client.clear()
        main.state.waiting = 0
        yield c
