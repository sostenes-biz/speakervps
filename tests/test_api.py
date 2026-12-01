import pytest

from app import keys, main

URL = "/v1/audio/transcriptions"


@pytest.fixture
def client(app_client):
    token, _ = keys.create_key("swiftbot", "test", None)
    app_client.api_key = token
    return app_client


def post(c, key="default", content=b"x" * 200, **data):
    key = c.api_key if key == "default" else key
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
    assert len(read) <= 1


def test_revoked_key_stops_working_immediately(client):
    assert post(client).status_code == 200
    key_id = keys.cache.lookup(client.api_key).id
    keys.revoke_key(key_id, "test", None)
    assert post(client).status_code == 401


# --- request size ---------------------------------------------------------

def test_content_length_over_limit_rejected_before_body(client):
    assert post(client, content=b"x" * (main.MAX_BODY_BYTES + 1)).status_code == 413


def test_chunked_body_over_limit_rejected(client):
    def body():
        for _ in range(main.MAX_BODY_BYTES // 65536 + 2):
            yield b"x" * 65536

    r = client.post(
        URL, content=body(),
        headers={"Authorization": f"Bearer {client.api_key}", "Content-Type": "multipart/form-data; boundary=x"},
    )
    assert r.status_code == 413


# --- routing --------------------------------------------------------------

@pytest.mark.parametrize("method,path", [("GET", "/docs"), ("GET", "/openapi.json"), ("GET", URL), ("POST", "/health"),
                                         ("PUT", "/console"), ("POST", "/"), ("DELETE", "/console/keys/1")])
def test_unknown_routes_404(client, method, path):
    assert client.request(method, path, headers={"Authorization": f"Bearer {client.api_key}"}).status_code == 404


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
    from app.audio import AudioRejected

    def reject(audio, max_seconds):
        raise AudioRejected("too long", "Audio longer than 900 seconds")

    monkeypatch.setattr(main, "probe_audio", reject)
    r = post(client)
    assert r.status_code == 400
    assert r.json()["error"]["message"] == "Audio longer than 900 seconds"
    assert main.state.model.calls == 0


def test_per_client_queue_limit(client, monkeypatch):
    key_id = keys.cache.lookup(client.api_key).id
    monkeypatch.setitem(main.state.per_client, key_id, main.MAX_QUEUE_PER_CLIENT)
    assert post(client).status_code == 429


def test_global_queue_limit(client, monkeypatch):
    monkeypatch.setattr(main.state, "waiting", main.MAX_QUEUE)
    assert post(client).status_code == 503


# --- happy path & usage ---------------------------------------------------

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


def test_usage_is_recorded(client):
    from app import stats

    post(client)
    post(client, response_format="xml")
    s = stats.summary(30)
    assert s["requests"] == 2
    assert s["ok"] == 1
    assert s["errors"] == 1
    assert s["audio_seconds"] == 3.0


def test_key_created_outside_this_process_is_accepted(client):
    """Keys inserted by another process (CLI/script) must work without a restart."""
    import time as _time
    from app import db

    token = "spk_" + "ab" * 24
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO api_keys (name, prefix, last4, key_hash, created_at) VALUES (?, ?, ?, ?, ?)",
            ("external", token[:8], token[-4:], keys.hash_key(token), _time.time()),
        )
    keys.cache._miss_reload_at = 0  # allow the miss-triggered reload right away
    assert post(client, key=token).status_code == 200


def test_revocation_outside_this_process_applies_after_ttl(client, monkeypatch):
    import time as _time
    from app import db

    assert post(client).status_code == 200
    with db.tx() as conn:
        conn.execute("UPDATE api_keys SET revoked_at = ?", (_time.time(),))
    monkeypatch.setattr(keys.KeyCache, "TTL", 0.0)
    assert post(client).status_code == 401
