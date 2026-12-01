import re
import time

import pyotp
import pytest

from app import auth, db, keys
from tests.conftest import ADMIN_PASSWORD, ADMIN_USER

NEW_PASSWORD = "uma frase longa e segura 2026"


def csrf_of(html: str) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


def totp_secret() -> str:
    with db.read() as conn:
        row = conn.execute("SELECT totp_secret_enc, totp_pending_enc FROM users").fetchone()
    return auth.decrypt(row["totp_secret_enc"] or row["totp_pending_enc"])


def code_at(offset_steps: int = 0) -> str:
    return pyotp.TOTP(totp_secret()).at(time.time() + 30 * offset_steps)


def first_access(c, username="maximo.admin"):
    """Run the forced first-access flow; returns recovery codes."""
    r = c.post("/console/login", data={"username": ADMIN_USER, "password": ADMIN_PASSWORD})
    assert r.status_code == 303 and r.headers["location"] == "/console/setup"
    page = c.get("/console/setup")
    r = c.post("/console/setup", data={"csrf": csrf_of(page.text), "current_password": ADMIN_PASSWORD,
                                       "username": username, "password": NEW_PASSWORD, "password_confirm": NEW_PASSWORD})
    assert r.headers["location"] == "/console/setup/2fa"
    page = c.get("/console/setup/2fa")
    assert "data:image/svg+xml;base64," in page.text
    r = c.post("/console/setup/2fa", data={"csrf": csrf_of(page.text), "code": code_at(0)})
    assert r.status_code == 200
    return re.findall(r"<span>([A-Z2-7]{4}-[A-Z2-7]{4}-[A-Z2-7]{4}-[A-Z2-7]{4})</span>", r.text)


def logout(c):
    page = c.get("/console")
    c.post("/console/logout", data={"csrf": csrf_of(page.text)})


def login(c, username="maximo.admin", password=NEW_PASSWORD, code=None):
    r = c.post("/console/login", data={"username": username, "password": password})
    assert r.headers.get("location") == "/console/login/2fa", r.text[:300]
    return c.post("/console/login/2fa", data={"code": code or code_at(1)})


# --- first access -----------------------------------------------------------

def test_console_requires_login(app_client):
    for path in ("/console", "/console/account", "/console/setup", "/console/setup/2fa", "/console/login/2fa"):
        r = app_client.get(path)
        assert r.status_code == 303 and r.headers["location"] == "/console/login", path


def test_first_access_forces_password_and_2fa(app_client):
    c = app_client
    c.post("/console/login", data={"username": ADMIN_USER, "password": ADMIN_PASSWORD})
    # cannot skip setup
    assert c.get("/console").headers["location"] == "/console/setup"
    page = c.get("/console/setup")
    weak = c.post("/console/setup", data={"csrf": csrf_of(page.text), "current_password": ADMIN_PASSWORD,
                                          "username": ADMIN_USER, "password": "curta", "password_confirm": "curta"})
    assert weak.status_code == 400
    reuse = c.post("/console/setup", data={"csrf": csrf_of(page.text), "current_password": ADMIN_PASSWORD,
                                           "username": ADMIN_USER, "password": ADMIN_PASSWORD, "password_confirm": ADMIN_PASSWORD})
    assert reuse.status_code == 400
    c.cookies.clear()

    codes = first_access(c)
    assert len(codes) == 10
    assert c.get("/console").status_code == 200
    # bootstrap credentials are dead now, and the username changed
    logout(c)
    r = c.post("/console/login", data={"username": ADMIN_USER, "password": ADMIN_PASSWORD})
    assert r.status_code == 401


def test_completing_setup_resets_failure_counter(app_client):
    app_client.post("/console/login", data={"username": ADMIN_USER, "password": "wrong password!!"})
    first_access(app_client)
    with db.read() as conn:
        assert conn.execute("SELECT failed_attempts FROM users").fetchone()[0] == 0


def test_wrong_2fa_code_during_setup(app_client):
    c = app_client
    c.post("/console/login", data={"username": ADMIN_USER, "password": ADMIN_PASSWORD})
    page = c.get("/console/setup")
    c.post("/console/setup", data={"csrf": csrf_of(page.text), "current_password": ADMIN_PASSWORD,
                                   "username": ADMIN_USER, "password": NEW_PASSWORD, "password_confirm": NEW_PASSWORD})
    page = c.get("/console/setup/2fa")
    r = c.post("/console/setup/2fa", data={"csrf": csrf_of(page.text), "code": "000000"})
    assert r.status_code == 400
    assert c.get("/console").headers["location"] == "/console/setup"


# --- login with 2FA -------------------------------------------------------------

def test_login_requires_totp_and_blocks_replay(app_client):
    c = app_client
    first_access(c)
    logout(c)
    code = code_at(1)
    assert login(c, code=code).headers["location"] == "/console"
    assert c.get("/console").status_code == 200
    logout(c)
    # same code again is a replay
    r = login(c, code=code)
    assert r.status_code == 401


def test_password_alone_does_not_open_console(app_client):
    c = app_client
    first_access(c)
    logout(c)
    c.post("/console/login", data={"username": "maximo.admin", "password": NEW_PASSWORD})
    assert c.get("/console").headers["location"] == "/console/login/2fa"


def test_too_many_wrong_codes_kill_partial_session(app_client):
    c = app_client
    first_access(c)
    logout(c)
    c.post("/console/login", data={"username": "maximo.admin", "password": NEW_PASSWORD})
    for _ in range(auth.MAX_MFA_ATTEMPTS):
        r = c.post("/console/login/2fa", data={"code": "123456"})
    assert r.status_code == 303 and r.headers["location"] == "/console/login"
    assert c.get("/console/login/2fa").headers["location"] == "/console/login"


def test_recovery_code_works_once(app_client):
    c = app_client
    codes = first_access(c)
    logout(c)
    c.post("/console/login", data={"username": "maximo.admin", "password": NEW_PASSWORD})
    r = c.post("/console/login/2fa", data={"recovery": codes[0].lower()})
    assert r.headers["location"].startswith("/console?recovery_left=9")
    logout(c)
    c.post("/console/login", data={"username": "maximo.admin", "password": NEW_PASSWORD})
    assert c.post("/console/login/2fa", data={"recovery": codes[0]}).status_code == 401


# --- brute force ----------------------------------------------------------------

def test_account_locks_after_repeated_failures(app_client):
    c = app_client
    first_access(c)
    logout(c)
    for _ in range(auth.ACCOUNT_LOCK_AFTER):
        assert c.post("/console/login", data={"username": "maximo.admin", "password": "wrong password!!"}).status_code == 401
    r = c.post("/console/login", data={"username": "maximo.admin", "password": NEW_PASSWORD})
    assert r.status_code == 429


def test_ip_blocked_after_many_failures(app_client):
    c = app_client
    for i in range(auth.IP_MAX_FAILURES):
        c.post("/console/login", data={"username": f"ghost{i}", "password": "x" * 12})
    r = c.post("/console/login", data={"username": ADMIN_USER, "password": ADMIN_PASSWORD})
    assert r.status_code == 429


def test_unknown_user_and_wrong_password_look_the_same(app_client):
    a = app_client.post("/console/login", data={"username": "nobody", "password": "x" * 12})
    b = app_client.post("/console/login", data={"username": ADMIN_USER, "password": "x" * 12})
    assert a.status_code == b.status_code == 401
    assert "Usuário ou senha inválidos." in a.text and "Usuário ou senha inválidos." in b.text


# --- CSRF / origin --------------------------------------------------------------

def test_post_without_csrf_or_from_other_origin_is_forbidden(app_client):
    c = app_client
    first_access(c)
    token = csrf_of(c.get("/console").text)
    assert c.post("/console/keys", data={"name": "x"}).status_code == 403
    assert c.post("/console/keys", data={"name": "x", "csrf": "forged"}).status_code == 403
    r = c.post("/console/keys", data={"name": "x", "csrf": token}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = c.post("/console/login", data={"username": "a", "password": "b"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


# --- keys -----------------------------------------------------------------------

def test_key_lifecycle_and_usage(app_client):
    c = app_client
    first_access(c)
    page = c.get("/console")
    assert "Nenhuma chave ainda" in page.text
    r = c.post("/console/keys", data={"csrf": csrf_of(page.text), "name": "swiftbot"})
    assert r.status_code == 200
    token = re.search(r'<code id="new-key">(spk_[0-9a-f]{48})</code>', r.text).group(1)

    api = c.post("/v1/audio/transcriptions", headers={"Authorization": f"Bearer {token}"},
                 files={"file": ("a.ogg", b"x" * 200, "audio/ogg")})
    assert api.status_code == 200

    page = c.get("/console")
    assert "swiftbot" in page.text
    assert token not in page.text  # full key is never shown again
    assert token[:8] + "…" + token[-4:] in page.text
    with db.read() as conn:
        key_id = conn.execute("SELECT id FROM api_keys").fetchone()["id"]
    assert "Minutos transcritos" in c.get(f"/console?key={key_id}&days=7").text

    c.post(f"/console/keys/{key_id}/rename", data={"csrf": csrf_of(page.text), "name": "swiftbot prod"})
    assert "swiftbot prod" in c.get("/console").text

    c.post(f"/console/keys/{key_id}/revoke", data={"csrf": csrf_of(page.text)})
    assert "Revogada" in c.get("/console").text
    api = c.post("/v1/audio/transcriptions", headers={"Authorization": f"Bearer {token}"},
                 files={"file": ("a.ogg", b"x" * 200, "audio/ogg")})
    assert api.status_code == 401


def test_key_name_is_escaped(app_client):
    c = app_client
    first_access(c)
    page = c.get("/console")
    c.post("/console/keys", data={"csrf": csrf_of(page.text), "name": "<script>alert(1)</script>"})
    keys.create_key("a<b>&\"c'", "test", None)  # bypass form validation to test template escaping
    html = c.get("/console").text
    assert "<script>alert(1)</script>" not in html
    assert "a<b>" not in html


# --- account --------------------------------------------------------------------

def test_change_password_needs_password_and_totp(app_client):
    c = app_client
    first_access(c)
    page = c.get("/console/account")
    new = "outra frase longa e segura 77"
    r = c.post("/console/account/password", data={"csrf": csrf_of(page.text), "current_password": NEW_PASSWORD,
                                                  "code": "000000", "password": new, "password_confirm": new})
    assert r.status_code == 400
    r = c.post("/console/account/password", data={"csrf": csrf_of(page.text), "current_password": NEW_PASSWORD,
                                                  "code": code_at(1), "password": new, "password_confirm": new})
    assert r.status_code == 303
    logout(c)
    assert c.post("/console/login", data={"username": "maximo.admin", "password": NEW_PASSWORD}).status_code == 401
    r = c.post("/console/login", data={"username": "maximo.admin", "password": new})
    assert r.headers["location"] == "/console/login/2fa"
    # the code already used for the change (step +1) cannot be replayed, nor an older one
    assert c.post("/console/login/2fa", data={"code": code_at(1)}).status_code == 401
    assert c.post("/console/login/2fa", data={"code": code_at(-1)}).status_code == 401


# --- headers & cookies ------------------------------------------------------------

def test_security_headers_and_cookie_flags(app_client):
    c = app_client
    home = c.get("/")
    assert home.status_code == 200
    assert "default-src 'none'" in home.headers["content-security-policy"]
    assert home.headers["x-frame-options"] == "DENY"
    r = c.post("/console/login", data={"username": ADMIN_USER, "password": ADMIN_PASSWORD})
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("__Host-spk_session=")
    for flag in ("HttpOnly", "Secure", "SameSite=strict", "Path=/"):
        assert flag.lower() in cookie.lower()
    assert c.get("/console/setup").headers["cache-control"] == "no-store"
    # regression: "no-referrer" makes browsers send "Origin: null" on form POSTs
    assert home.headers["referrer-policy"] == "same-origin"


def test_null_origin_is_rejected(app_client):
    r = app_client.post("/console/login", data={"username": ADMIN_USER, "password": ADMIN_PASSWORD},
                        headers={"Origin": "null"})
    assert r.status_code == 403


def test_reset_admin_cli(app_client, capsys):
    from app import cli

    first_access(app_client)
    cli.reset_admin()
    out = capsys.readouterr().out
    temp = re.search(r"Temporary password: (\S+)", out).group(1)
    app_client.cookies.clear()
    r = app_client.post("/console/login", data={"username": "maximo.admin", "password": temp})
    assert r.headers["location"] == "/console/setup"
