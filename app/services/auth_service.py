"""Authentication, user management, and signed Web session tokens."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AppUser

_PBKDF2_ITERATIONS = 120_000
_SESSION_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 days
_FALLBACK_SECRET = secrets.token_hex(32)


def _auth_secret() -> bytes:
    secret = os.getenv("AUTH_SECRET", "").strip()
    if not secret:
        secret = _FALLBACK_SECRET
    return secret.encode("utf-8")


def hash_password(password: str) -> str:
    """Return salted PBKDF2-SHA256 hash string."""
    if not password:
        raise ValueError("Password cannot be empty")
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        _PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time verification against a stored PBKDF2 hash."""
    try:
        scheme, iters_str, salt, expected_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            int(iters_str),
        )
        return hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def ensure_default_admin(session: Session) -> AppUser:
    """Create the default admin/admin123 user if no users exist yet."""
    existing = session.scalar(select(AppUser).limit(1))
    if existing:
        return existing
    admin = AppUser(
        username="admin",
        full_name="Store Admin",
        role="ADMIN",
        password_hash=hash_password("admin123"),
        is_active=True,
    )
    session.add(admin)
    session.flush()
    return admin


def authenticate_user(
    session: Session, username: str, password: str
) -> AppUser | None:
    """Verify username & password; return active AppUser or None."""
    ensure_default_admin(session)
    uname = (username or "").strip().lower()
    if not uname or not password:
        return None
    user = session.scalar(
        select(AppUser).where(AppUser.username == uname).limit(1)
    )
    if not user or not user.is_active:
        return None
    if not verify_password(password, user.password_hash):
        return None
    user.last_login_at = datetime.now()
    session.flush()
    return user


def list_users(session: Session) -> list[AppUser]:
    ensure_default_admin(session)
    return list(session.scalars(select(AppUser).order_by(AppUser.id)))


def create_user(
    session: Session,
    *,
    username: str,
    password: str,
    full_name: str = "",
    role: str = "CASHIER",
) -> AppUser:
    uname = (username or "").strip().lower()
    if not uname:
        raise ValueError("Username is required")
    if len(password or "") < 4:
        raise ValueError("Password must be at least 4 characters")
    existing = session.scalar(
        select(AppUser).where(AppUser.username == uname).limit(1)
    )
    if existing:
        raise ValueError(f"Username '{uname}' already exists")
    norm_role = "ADMIN" if (role or "").upper() == "ADMIN" else "CASHIER"
    user = AppUser(
        username=uname,
        full_name=(full_name or uname).strip(),
        role=norm_role,
        password_hash=hash_password(password),
        is_active=True,
    )
    session.add(user)
    session.flush()
    return user


def update_user_password(
    session: Session, user_id: int, new_password: str
) -> AppUser:
    if len(new_password or "") < 4:
        raise ValueError("Password must be at least 4 characters")
    user = session.get(AppUser, user_id)
    if not user:
        raise ValueError("User not found")
    user.password_hash = hash_password(new_password)
    session.flush()
    return user


def set_user_active(
    session: Session, user_id: int, is_active: bool
) -> AppUser:
    user = session.get(AppUser, user_id)
    if not user:
        raise ValueError("User not found")
    if user.username == "admin" and not is_active:
        raise ValueError("Default 'admin' account cannot be disabled")
    user.is_active = bool(is_active)
    session.flush()
    return user


def create_session_token(user: AppUser) -> str:
    """Create a signed HMAC session token for Web POS cookies."""
    payload = {
        "uid": user.id,
        "username": user.username,
        "full_name": user.full_name,
        "role": user.role,
        "exp": int(time.time()) + _SESSION_TTL_SECONDS,
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii")
    sig = hmac.new(_auth_secret(), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_session_token(token: str | None) -> dict[str, Any] | None:
    """Validate HMAC signature & expiry of a Web POS session token."""
    if not token or "." not in token:
        return None
    try:
        b64, sig = token.rsplit(".", 1)
        expected = hmac.new(
            _auth_secret(), b64.encode("ascii"), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(base64.urlsafe_b64decode(b64.encode("ascii")))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None
