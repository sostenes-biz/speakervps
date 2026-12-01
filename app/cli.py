"""Break-glass administration, run on the server:

    docker compose exec speakervps python -m app.cli reset-admin

Resets the admin to a random temporary password, disables 2FA (re-enrolled
on next login) and ends every console session. Only someone with shell
access to the server can run it.
"""

from __future__ import annotations

import secrets
import sys
import time

from app import auth, db


def reset_admin() -> None:
    db.init()
    password = secrets.token_urlsafe(18)
    with db.tx() as conn:
        user = conn.execute("SELECT id, username FROM users ORDER BY id LIMIT 1").fetchone()
        if not user:
            sys.exit("No admin user exists; set ADMIN_BOOTSTRAP_USER/PASSWORD and restart.")
        conn.execute(
            "UPDATE users SET password_hash = ?, must_change_password = 1, totp_enabled = 0, totp_secret_enc = NULL, "
            "totp_pending_enc = NULL, totp_last_step = 0, failed_attempts = 0, locked_until = 0, updated_at = ? "
            "WHERE id = ?",
            (auth.hash_password(password), time.time(), user["id"]),
        )
        conn.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user["id"],))
        auth.delete_user_sessions(conn, user["id"])
        conn.execute("DELETE FROM ip_throttle")
        db.audit(conn, "cli.reset_admin", user["username"])
    print(f"User: {user['username']}")
    print(f"Temporary password: {password}")
    print("On next login you must set a new password and enroll 2FA again.")


COMMANDS = {"reset-admin": reset_admin}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in COMMANDS:
        sys.exit(f"usage: python -m app.cli {{{','.join(COMMANDS)}}}")
    COMMANDS[sys.argv[1]]()
