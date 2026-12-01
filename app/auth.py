"""Console authentication: passwords, TOTP, recovery codes, sessions, throttling."""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import os
import re
import secrets
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

import pyotp
import qrcode
import qrcode.image.svg
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet

from app import db

ISSUER = "speakervps"
SESSION_COOKIE = "__Host-spk_session"
IDLE_TIMEOUT = 30 * 60
ABSOLUTE_TIMEOUT = 12 * 3600
PARTIAL_TIMEOUT = 10 * 60  # sessions still in login 2FA or first-access setup
MAX_MFA_ATTEMPTS = 5
ACCOUNT_LOCK_AFTER = 5
ACCOUNT_LOCK_BASE = 15 * 60
ACCOUNT_LOCK_MAX = 24 * 3600
IP_MAX_FAILURES = 10
IP_WINDOW = 15 * 60
IP_BLOCK = 15 * 60
RECOVERY_CODE_COUNT = 10

USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,32}$")
COMMON_PASSWORDS = {
    "123456789012", "password1234", "senha1234567", "qwertyuiop12", "administrator", "speakervps123",
}

_hasher = PasswordHasher()  # Argon2id with the library's current recommended parameters
_DUMMY_HASH = _hasher.hash(secrets.token_hex(16))


# --- secrets at rest ------------------------------------------------------

def _fernet() -> Fernet:
    path = Path(os.getenv("APP_SECRET_FILE", "/run/secrets/app_secret"))
    return Fernet(path.read_text().strip().encode())


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    return _fernet().decrypt(value.encode()).decode()


# --- passwords ------------------------------------------------------------

def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored: str | None, password: str) -> bool:
    try:
        return _hasher.verify(stored or _DUMMY_HASH, password) and stored is not None
    except (VerificationError, InvalidHashError):
        return False


def password_problem(password: str, username: str, old_password: str | None = None) -> str | None:
    if len(password) < 12:
        return "A senha precisa ter pelo menos 12 caracteres."
    if len(password) > 128:
        return "A senha pode ter no máximo 128 caracteres."
    lowered = password.lower()
    if username and username.lower() in lowered:
        return "A senha não pode conter o nome de usuário."
    if lowered in COMMON_PASSWORDS or len(set(password)) < 6:
        return "Essa senha é fácil demais de adivinhar."
    if old_password is not None and hmac.compare_digest(password, old_password):
        return "A nova senha precisa ser diferente da atual."
    bootstrap = os.getenv("ADMIN_BOOTSTRAP_PASSWORD")
    if bootstrap and hmac.compare_digest(password, bootstrap):
        return "Não reutilize a senha inicial."
    return None


def username_problem(username: str) -> str | None:
    if not USERNAME_RE.match(username):
        return "Use de 3 a 32 caracteres: letras minúsculas, números, ponto, hífen ou sublinhado."
    return None


# --- TOTP -----------------------------------------------------------------

def new_totp_secret() -> str:
    return pyotp.random_base32()


def totp_uri(secret: str, username: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=username, issuer_name=ISSUER)


def qr_data_uri(text: str) -> str:
    img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return "data:image/svg+xml;base64," + base64.b64encode(buf.getvalue()).decode()


def totp_step(secret: str, code: str, last_step: int) -> int | None:
    """Return the matched time step if `code` is valid and newer than `last_step` (no replay)."""
    code = re.sub(r"\s", "", code)
    if not re.fullmatch(r"\d{6}", code):
        return None
    totp = pyotp.TOTP(secret)
    now_step = int(time.time()) // totp.interval
    for step in (now_step - 1, now_step, now_step + 1):
        if step > last_step and hmac.compare_digest(totp.generate_otp(step), code):
            return step
    return None


# --- recovery codes ---------------------------------------------------------

def _hash_recovery(code: str) -> str:
    return hashlib.sha256(code.replace("-", "").upper().encode()).hexdigest()


def new_recovery_codes(conn: sqlite3.Connection, user_id: int) -> list[str]:
    conn.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user_id,))
    codes = []
    for _ in range(RECOVERY_CODE_COUNT):
        raw = base64.b32encode(secrets.token_bytes(10)).decode()  # 80 bits
        code = "-".join(raw[i:i + 4] for i in range(0, 16, 4))
        conn.execute("INSERT INTO recovery_codes (user_id, code_hash) VALUES (?, ?)", (user_id, _hash_recovery(code)))
        codes.append(code)
    return codes


def use_recovery_code(conn: sqlite3.Connection, user_id: int, code: str) -> bool:
    digest = _hash_recovery(code.strip())
    rows = conn.execute(
        "SELECT id, code_hash FROM recovery_codes WHERE user_id = ? AND used_at IS NULL", (user_id,)
    ).fetchall()
    for row in rows:
        if hmac.compare_digest(row["code_hash"], digest):
            conn.execute("UPDATE recovery_codes SET used_at = ? WHERE id = ?", (time.time(), row["id"]))
            return True
    return False


def remaining_recovery_codes(conn: sqlite3.Connection, user_id: int) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM recovery_codes WHERE user_id = ? AND used_at IS NULL", (user_id,)
    ).fetchone()[0]


# --- throttling -------------------------------------------------------------

def ip_blocked(conn: sqlite3.Connection, ip: str) -> bool:
    row = conn.execute("SELECT blocked_until FROM ip_throttle WHERE ip = ?", (ip,)).fetchone()
    return bool(row and row["blocked_until"] > time.time())


def ip_failure(conn: sqlite3.Connection, ip: str) -> None:
    now = time.time()
    row = conn.execute("SELECT failures, window_start FROM ip_throttle WHERE ip = ?", (ip,)).fetchone()
    if not row or now - row["window_start"] > IP_WINDOW:
        conn.execute(
            "INSERT OR REPLACE INTO ip_throttle (ip, failures, window_start, blocked_until) VALUES (?, 1, ?, 0)",
            (ip, now),
        )
        return
    failures = row["failures"] + 1
    blocked = now + IP_BLOCK if failures >= IP_MAX_FAILURES else 0
    conn.execute("UPDATE ip_throttle SET failures = ?, blocked_until = ? WHERE ip = ?", (failures, blocked, ip))


def account_locked(user: sqlite3.Row | None) -> bool:
    return bool(user and user["locked_until"] > time.time())


def account_failure(conn: sqlite3.Connection, user_id: int) -> None:
    row = conn.execute("SELECT failed_attempts FROM users WHERE id = ?", (user_id,)).fetchone()
    failures = row["failed_attempts"] + 1
    locked_until = 0.0
    if failures % ACCOUNT_LOCK_AFTER == 0:
        doublings = failures // ACCOUNT_LOCK_AFTER - 1
        locked_until = time.time() + min(ACCOUNT_LOCK_BASE * 2**doublings, ACCOUNT_LOCK_MAX)
    conn.execute(
        "UPDATE users SET failed_attempts = ?, locked_until = MAX(locked_until, ?) WHERE id = ?",
        (failures, locked_until, user_id),
    )


def account_success(conn: sqlite3.Connection, user_id: int) -> None:
    conn.execute("UPDATE users SET failed_attempts = 0, locked_until = 0 WHERE id = ?", (user_id,))


# --- sessions -----------------------------------------------------------------

@dataclass
class Session:
    token_hash: str
    user_id: int
    username: str
    stage: str  # "mfa" | "setup" | "full"
    csrf: str
    mfa_attempts: int


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(conn: sqlite3.Connection, user_id: int, stage: str) -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    ttl = ABSOLUTE_TIMEOUT if stage == "full" else PARTIAL_TIMEOUT
    conn.execute(
        "INSERT INTO sessions (token_hash, user_id, stage, csrf, created_at, last_seen, expires_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (_token_hash(token), user_id, stage, secrets.token_urlsafe(32), now, now, now + ttl),
    )
    return token


def load_session(conn: sqlite3.Connection, token: str | None) -> Session | None:
    if not token or len(token) > 128:
        return None
    now = time.time()
    row = conn.execute(
        "SELECT s.*, u.username FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?",
        (_token_hash(token),),
    ).fetchone()
    if not row:
        return None
    idle_limit = IDLE_TIMEOUT if row["stage"] == "full" else PARTIAL_TIMEOUT
    if row["expires_at"] < now or now - row["last_seen"] > idle_limit:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (row["token_hash"],))
        return None
    conn.execute("UPDATE sessions SET last_seen = ? WHERE token_hash = ?", (now, row["token_hash"]))
    return Session(row["token_hash"], row["user_id"], row["username"], row["stage"], row["csrf"], row["mfa_attempts"])


def delete_session(conn: sqlite3.Connection, token_hash: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))


def delete_user_sessions(conn: sqlite3.Connection, user_id: int, keep: str | None = None) -> None:
    conn.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash IS NOT ?", (user_id, keep))


def csrf_ok(session: Session, submitted: str | None) -> bool:
    return bool(submitted) and hmac.compare_digest(session.csrf, submitted)


# --- bootstrap ------------------------------------------------------------------

def bootstrap_admin() -> str | None:
    """Create the initial admin from ADMIN_BOOTSTRAP_* when no user exists."""
    username = (os.getenv("ADMIN_BOOTSTRAP_USER") or "").strip().lower()
    password = os.getenv("ADMIN_BOOTSTRAP_PASSWORD") or ""
    with db.tx() as conn:
        if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return None
        if not username or not password:
            return "no admin user exists and ADMIN_BOOTSTRAP_USER/PASSWORD are not set"
        now = time.time()
        conn.execute(
            "INSERT INTO users (username, password_hash, must_change_password, created_at, updated_at) "
            "VALUES (?, ?, 1, ?, ?)",
            (username, hash_password(password), now, now),
        )
        db.audit(conn, "user.bootstrap", username)
    return f"created initial admin '{username}' (must change password and enroll 2FA on first login)"
