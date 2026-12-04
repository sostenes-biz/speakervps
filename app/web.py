"""Public home page and the API-key console (session + TOTP protected)."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import time
from pathlib import Path

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from app import auth, db, keys, stats

log = logging.getLogger("speakervps")

BASE_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=BASE_DIR / "templates")
PUBLIC_ORIGIN = (os.getenv("PUBLIC_ORIGIN") or f"https://{os.getenv('DOMAIN', 'localhost')}").rstrip("/")
templates.env.globals.update(
    fmt_minutes=stats.fmt_minutes, fmt_int=stats.fmt_int, fmt_ts=stats.fmt_ts, public_origin=PUBLIC_ORIGIN
)
STATIC_DIR = BASE_DIR / "static"
_asset_urls: dict[str, str] = {}


def asset(path: str) -> str:
    """Static URL with a content hash, so browsers never keep an old copy after a deploy."""
    url = _asset_urls.get(path)
    if url is None:
        digest = hashlib.sha256((STATIC_DIR / path).read_bytes()).hexdigest()[:10]
        url = _asset_urls[path] = f"/static/{path}?v={digest}"
    return url


templates.env.globals["asset"] = asset
KEY_NAME_RE = re.compile(r"^[\w .:/@()-]{1,60}$", re.UNICODE)

router = APIRouter()


class Redirect(Exception):
    def __init__(self, url: str):
        self.url = url


class Forbidden(Exception):
    pass


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def render(request: Request, template: str, status: int = 200, **ctx) -> HTMLResponse:
    return templates.TemplateResponse(request, template, ctx, status_code=status)


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        auth.SESSION_COOKIE, token, httponly=True, secure=True, samesite="strict", path="/", max_age=auth.ABSOLUTE_TIMEOUT
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(auth.SESSION_COOKIE, path="/", secure=True, httponly=True, samesite="strict")


def redirect(url: str, token: str | None = None, clear: bool = False) -> RedirectResponse:
    response = RedirectResponse(url, status_code=303)
    if token:
        set_session_cookie(response, token)
    if clear:
        clear_session_cookie(response)
    return response


def check_origin(request: Request) -> None:
    """Every console POST must come from our own pages (CSRF defense in depth)."""
    origin = request.headers.get("origin")
    if origin is None:
        referer = request.headers.get("referer", "")
        origin = "/".join(referer.split("/")[:3]) if referer else None
    if origin != PUBLIC_ORIGIN:
        raise Forbidden


def session_for(request: Request, *stages: str) -> auth.Session:
    """Load the session and require one of `stages`, redirecting to the right step otherwise."""
    with db.tx() as conn:
        session = auth.load_session(conn, request.cookies.get(auth.SESSION_COOKIE))
    if session is None:
        raise Redirect("/console/login")
    if session.stage not in stages:
        raise Redirect({"mfa": "/console/login/2fa", "setup": "/console/setup", "full": "/console"}[session.stage])
    return session


def require_post(request: Request, session: auth.Session, csrf: str | None) -> None:
    check_origin(request)
    if not auth.csrf_ok(session, csrf):
        raise Forbidden


def get_user(conn, user_id: int):
    return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


# --- home -----------------------------------------------------------------

@router.get("/", response_class=HTMLResponse)
def home(request: Request):
    return render(request, "home.html")


# --- login ----------------------------------------------------------------

@router.get("/console/login", response_class=HTMLResponse)
def login_page(request: Request):
    return render(request, "console/login.html")


@router.post("/console/login")
def login(request: Request, username: str = Form(""), password: str = Form("")):
    check_origin(request)
    ip = client_ip(request)
    username = username.strip().lower()[:64]
    generic = "Usuário ou senha inválidos."
    with db.tx() as conn:
        if auth.ip_blocked(conn, ip):
            db.audit(conn, "login.blocked_ip", username, None, ip)
            return render(request, "console/login.html", 429, error="Muitas tentativas. Tente novamente em alguns minutos.")
        user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        valid = auth.verify_password(user["password_hash"] if user else None, password[:256])
        if user and auth.account_locked(user):
            auth.ip_failure(conn, ip)
            db.audit(conn, "login.locked", username, None, ip)
            return render(request, "console/login.html", 429, error="Muitas tentativas. Tente novamente em alguns minutos.")
        if not valid:
            auth.ip_failure(conn, ip)
            if user:
                auth.account_failure(conn, user["id"])
            db.audit(conn, "login.failed", username, None, ip)
            return render(request, "console/login.html", 401, error=generic, username=username)
        if user["must_change_password"] or not user["totp_enabled"]:
            stage = "setup"
        else:
            stage = "mfa"
        token = auth.create_session(conn, user["id"], stage)
        db.audit(conn, f"login.password_ok.{stage}", username, None, ip)
    return redirect("/console/setup" if stage == "setup" else "/console/login/2fa", token)


@router.get("/console/login/2fa", response_class=HTMLResponse)
def mfa_page(request: Request):
    session_for(request, "mfa")
    return render(request, "console/mfa.html")


@router.post("/console/login/2fa")
def mfa(request: Request, code: str = Form(""), recovery: str = Form("")):
    check_origin(request)
    session = session_for(request, "mfa")
    ip = client_ip(request)
    with db.tx() as conn:
        user = get_user(conn, session.user_id)
        ok = False
        used_recovery = False
        if recovery.strip():
            ok = used_recovery = auth.use_recovery_code(conn, user["id"], recovery[:64])
        elif user["totp_enabled"] and user["totp_secret_enc"]:
            step = auth.totp_step(auth.decrypt(user["totp_secret_enc"]), code[:16], user["totp_last_step"])
            if step is not None:
                conn.execute("UPDATE users SET totp_last_step = ? WHERE id = ?", (step, user["id"]))
                ok = True
        if not ok:
            auth.ip_failure(conn, ip)
            auth.account_failure(conn, user["id"])
            attempts = session.mfa_attempts + 1
            db.audit(conn, "login.mfa_failed", user["username"], None, ip)
            if attempts >= auth.MAX_MFA_ATTEMPTS or auth.account_locked(get_user(conn, user["id"])):
                auth.delete_session(conn, session.token_hash)
                return redirect("/console/login", clear=True)
            conn.execute("UPDATE sessions SET mfa_attempts = ? WHERE token_hash = ?", (attempts, session.token_hash))
            return render(request, "console/mfa.html", 401, error="Código inválido.")
        auth.account_success(conn, user["id"])
        auth.delete_session(conn, session.token_hash)
        token = auth.create_session(conn, user["id"], "full")
        db.audit(conn, "login.success" + (".recovery_code" if used_recovery else ""), user["username"], None, ip)
        left = auth.remaining_recovery_codes(conn, user["id"])
    response = redirect("/console?recovery_left=%d" % left if used_recovery else "/console", token)
    return response


@router.post("/console/logout")
def logout(request: Request, csrf: str = Form("")):
    try:
        session = session_for(request, "mfa", "setup", "full")
    except Redirect:
        return redirect("/console/login", clear=True)
    require_post(request, session, csrf)
    with db.tx() as conn:
        auth.delete_session(conn, session.token_hash)
        db.audit(conn, "logout", session.username, None, client_ip(request))
    return redirect("/console/login", clear=True)


# --- first access setup -------------------------------------------------------

@router.get("/console/setup", response_class=HTMLResponse)
def setup_page(request: Request):
    session = session_for(request, "setup")
    with db.read() as conn:
        user = get_user(conn, session.user_id)
    if not user["must_change_password"]:
        raise Redirect("/console/setup/2fa")
    return render(request, "console/setup.html", session=session, username=user["username"])


@router.post("/console/setup")
def setup(request: Request, csrf: str = Form(""), username: str = Form(""), password: str = Form(""),
          password_confirm: str = Form(""), current_password: str = Form("")):
    session = session_for(request, "setup")
    require_post(request, session, csrf)
    username = username.strip().lower()
    with db.tx() as conn:
        user = get_user(conn, session.user_id)
        if not user["must_change_password"]:
            raise Redirect("/console/setup/2fa")
        problem = (
            None if auth.verify_password(user["password_hash"], current_password[:256]) else "Senha atual incorreta."
        ) or auth.username_problem(username)
        if not problem and username != user["username"]:
            if conn.execute("SELECT 1 FROM users WHERE username = ? AND id != ?", (username, user["id"])).fetchone():
                problem = "Esse nome de usuário já está em uso."
        problem = problem or auth.password_problem(password, username, current_password)
        if not problem and password != password_confirm:
            problem = "As senhas não conferem."
        if problem:
            return render(request, "console/setup.html", 400, session=session, username=username, error=problem)
        conn.execute(
            "UPDATE users SET username = ?, password_hash = ?, must_change_password = 0, updated_at = ? WHERE id = ?",
            (username, auth.hash_password(password), time.time(), user["id"]),
        )
        db.audit(conn, "setup.password_changed", username, f"from={user['username']}", client_ip(request))
    return redirect("/console/setup/2fa")


@router.get("/console/setup/2fa", response_class=HTMLResponse)
def setup_2fa_page(request: Request):
    session = session_for(request, "setup")
    with db.tx() as conn:
        user = get_user(conn, session.user_id)
        if user["must_change_password"]:
            raise Redirect("/console/setup")
        if user["totp_pending_enc"]:
            secret = auth.decrypt(user["totp_pending_enc"])
        else:
            secret = auth.new_totp_secret()
            conn.execute("UPDATE users SET totp_pending_enc = ? WHERE id = ?", (auth.encrypt(secret), user["id"]))
    return render(request, "console/setup_2fa.html", session=session, **_totp_ctx(secret, user["username"]))


def _totp_ctx(secret: str, username: str) -> dict:
    grouped = " ".join(secret[i:i + 4] for i in range(0, len(secret), 4))
    return {"qr": auth.qr_data_uri(auth.totp_uri(secret, username)), "secret": grouped}


@router.post("/console/setup/2fa")
def setup_2fa(request: Request, csrf: str = Form(""), code: str = Form("")):
    session = session_for(request, "setup")
    require_post(request, session, csrf)
    ip = client_ip(request)
    with db.tx() as conn:
        user = get_user(conn, session.user_id)
        if user["must_change_password"] or not user["totp_pending_enc"]:
            raise Redirect("/console/setup")
        secret = auth.decrypt(user["totp_pending_enc"])
        step = auth.totp_step(secret, code[:16], 0)
        if step is None:
            auth.ip_failure(conn, ip)
            return render(request, "console/setup_2fa.html", 400, session=session,
                          error="Código inválido. Confira o horário do celular e tente de novo.",
                          **_totp_ctx(secret, user["username"]))
        conn.execute(
            "UPDATE users SET totp_secret_enc = ?, totp_pending_enc = NULL, totp_enabled = 1, totp_last_step = ?, "
            "updated_at = ? WHERE id = ?",
            (user["totp_pending_enc"], step, time.time(), user["id"]),
        )
        codes = auth.new_recovery_codes(conn, user["id"])
        auth.account_success(conn, user["id"])
        auth.delete_user_sessions(conn, user["id"])
        token = auth.create_session(conn, user["id"], "full")
        db.audit(conn, "setup.totp_enabled", user["username"], None, ip)
        new_session = auth.load_session(conn, token)
    response = render(request, "console/recovery_codes.html", session=new_session, codes=codes, first_time=True)
    set_session_cookie(response, token)
    return response


# --- dashboard & keys ----------------------------------------------------------

def _period(days: str | None) -> int:
    try:
        value = int(days or 30)
    except ValueError:
        value = 30
    return value if value in stats.PERIODS else 30


def dashboard_ctx(request: Request, session: auth.Session, days: int, key_id: int | None) -> dict:
    all_keys = stats.keys_with_usage(days)
    selected = next((k for k in all_keys if k["id"] == key_id), None)
    key_id = selected["id"] if selected else None
    return {
        "session": session,
        "days": days,
        "periods": stats.PERIODS,
        "keys": all_keys,
        "active_count": sum(1 for k in all_keys if not k["revoked_at"]),
        "selected": selected,
        "summary": stats.summary(days, key_id),
        "chart": stats.chart_svg(stats.daily(days, key_id)),
    }


@router.get("/console", response_class=HTMLResponse)
def dashboard(request: Request, days: str | None = None, key: str | None = None, recovery_left: str | None = None):
    session = session_for(request, "full")
    key_id = int(key) if key and key.isdigit() else None
    ctx = dashboard_ctx(request, session, _period(days), key_id)
    if recovery_left and recovery_left.isdigit():
        ctx["notice"] = f"Você entrou com um código de recuperação. Restam {int(recovery_left)}."
    return render(request, "console/dashboard.html", **ctx)


def _clean_name(name: str) -> str | None:
    name = " ".join(name.split())
    return name if KEY_NAME_RE.match(name) else None


@router.post("/console/keys")
def create_key(request: Request, csrf: str = Form(""), name: str = Form("")):
    session = session_for(request, "full")
    require_post(request, session, csrf)
    clean = _clean_name(name)
    if not clean:
        ctx = dashboard_ctx(request, session, 30, None)
        return render(request, "console/dashboard.html", 400, error="Nome inválido: use até 60 caracteres.", **ctx)
    token, key_id = keys.create_key(clean, session.username, client_ip(request))
    log.info("key created id=%d by=%s", key_id, session.username)
    response = render(request, "console/key_created.html", session=session, token=token, key_name=clean)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("/console/keys/{key_id}/revoke")
def revoke_key(request: Request, key_id: int, csrf: str = Form("")):
    session = session_for(request, "full")
    require_post(request, session, csrf)
    keys.revoke_key(key_id, session.username, client_ip(request))
    log.info("key revoked id=%d by=%s", key_id, session.username)
    return redirect("/console")


@router.post("/console/keys/{key_id}/rename")
def rename_key(request: Request, key_id: int, csrf: str = Form(""), name: str = Form("")):
    session = session_for(request, "full")
    require_post(request, session, csrf)
    clean = _clean_name(name)
    if clean:
        keys.rename_key(key_id, clean, session.username, client_ip(request))
    return redirect(f"/console?key={key_id}")


# --- account ---------------------------------------------------------------------

@router.get("/console/account", response_class=HTMLResponse)
def account_page(request: Request):
    session = session_for(request, "full")
    with db.read() as conn:
        left = auth.remaining_recovery_codes(conn, session.user_id)
    return render(request, "console/account.html", session=session, recovery_left=left)


def _account_error(request, session, message, status=400):
    with db.read() as conn:
        left = auth.remaining_recovery_codes(conn, session.user_id)
    return render(request, "console/account.html", status, session=session, recovery_left=left, error=message)


def _check_reauth(conn, user, current_password: str, code: str) -> str | None:
    """Sensitive account changes need both the current password and a fresh TOTP code."""
    if not auth.verify_password(user["password_hash"], current_password[:256]):
        return "Senha atual incorreta."
    step = auth.totp_step(auth.decrypt(user["totp_secret_enc"]), code[:16], user["totp_last_step"])
    if step is None:
        return "Código de autenticação inválido."
    conn.execute("UPDATE users SET totp_last_step = ? WHERE id = ?", (step, user["id"]))
    return None


@router.post("/console/account/password")
def change_password(request: Request, csrf: str = Form(""), current_password: str = Form(""), code: str = Form(""),
                    password: str = Form(""), password_confirm: str = Form("")):
    session = session_for(request, "full")
    require_post(request, session, csrf)
    ip = client_ip(request)
    with db.tx() as conn:
        user = get_user(conn, session.user_id)
        problem = _check_reauth(conn, user, current_password, code)
        if problem:
            auth.ip_failure(conn, ip)
            auth.account_failure(conn, user["id"])
        problem = problem or auth.password_problem(password, user["username"], current_password)
        if not problem and password != password_confirm:
            problem = "As senhas não conferem."
        if not problem:
            conn.execute("UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                         (auth.hash_password(password), time.time(), user["id"]))
            auth.delete_user_sessions(conn, user["id"], keep=session.token_hash)
            db.audit(conn, "account.password_changed", user["username"], None, ip)
    if problem:
        return _account_error(request, session, problem)
    return redirect("/console/account?ok=password")


@router.post("/console/account/username")
def change_username(request: Request, csrf: str = Form(""), current_password: str = Form(""), code: str = Form(""),
                    username: str = Form("")):
    session = session_for(request, "full")
    require_post(request, session, csrf)
    ip = client_ip(request)
    username = username.strip().lower()
    with db.tx() as conn:
        user = get_user(conn, session.user_id)
        problem = _check_reauth(conn, user, current_password, code)
        if problem:
            auth.ip_failure(conn, ip)
            auth.account_failure(conn, user["id"])
        problem = problem or auth.username_problem(username)
        if not problem and conn.execute(
            "SELECT 1 FROM users WHERE username = ? AND id != ?", (username, user["id"])
        ).fetchone():
            problem = "Esse nome de usuário já está em uso."
        if not problem:
            conn.execute("UPDATE users SET username = ?, updated_at = ? WHERE id = ?", (username, time.time(), user["id"]))
            db.audit(conn, "account.username_changed", username, f"from={user['username']}", ip)
    if problem:
        return _account_error(request, session, problem)
    return redirect("/console/account?ok=username")


@router.post("/console/account/recovery")
def regenerate_recovery(request: Request, csrf: str = Form(""), current_password: str = Form(""), code: str = Form("")):
    session = session_for(request, "full")
    require_post(request, session, csrf)
    ip = client_ip(request)
    with db.tx() as conn:
        user = get_user(conn, session.user_id)
        problem = _check_reauth(conn, user, current_password, code)
        if problem:
            auth.ip_failure(conn, ip)
            auth.account_failure(conn, user["id"])
        else:
            codes = auth.new_recovery_codes(conn, user["id"])
            db.audit(conn, "account.recovery_regenerated", user["username"], None, ip)
    if problem:
        return _account_error(request, session, problem)
    response = render(request, "console/recovery_codes.html", session=session, codes=codes, first_time=False)
    response.headers["Cache-Control"] = "no-store"
    return response
