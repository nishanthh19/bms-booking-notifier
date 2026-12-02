import base64
import hashlib
import hmac
import json
import time
from typing import Optional
from fastapi import HTTPException, Request, status
from app.config import settings

SESSION_COOKIE_NAME = "bms_session"
SESSION_MAX_AGE_SECONDS = 30 * 24 * 60 * 60


def verify_credentials(username: str, password: str) -> bool:
    """Constant-time validation against configured single-account credentials."""
    u_ok = hmac.compare_digest((username or "").strip().encode("utf-8"), settings.AUTH_USERNAME.encode("utf-8"))
    p_ok = hmac.compare_digest((password or "").encode("utf-8"), settings.AUTH_PASSWORD.encode("utf-8"))
    return u_ok and p_ok


def create_session_token(username: str, ttl_seconds: int = SESSION_MAX_AGE_SECONDS) -> str:
    payload = {
        "u": username,
        "exp": int(time.time()) + ttl_seconds,
    }
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii")
    sig = hmac.new(
        settings.effective_auth_secret.encode("utf-8"),
        raw.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{raw}.{sig}"


def verify_session_token(token: Optional[str]) -> Optional[str]:
    if not token or "." not in token:
        return None
    raw, sig = token.rsplit(".", 1)
    expected = hmac.new(
        settings.effective_auth_secret.encode("utf-8"),
        raw.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        padded = raw + "=" * (-len(raw) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        if payload.get("exp", 0) < time.time():
            return None
        user = payload.get("u", "")
        if hmac.compare_digest(user.encode("utf-8"), settings.AUTH_USERNAME.encode("utf-8")):
            return user
    except Exception:
        return None
    return None


def get_authenticated_user(request: Request) -> Optional[str]:
    # 1. Cookie session
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    user = verify_session_token(cookie_token)
    if user:
        return user

    # 2. Authorization header (Bearer session token or Basic credentials)
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return verify_session_token(auth_header[7:].strip())

    if auth_header.startswith("Basic "):
        try:
            decoded = base64.b64decode(auth_header[6:].strip()).decode("utf-8")
            if ":" in decoded:
                u, p = decoded.split(":", 1)
                if verify_credentials(u, p):
                    return settings.AUTH_USERNAME
        except Exception:
            return None

    return None


def require_auth(request: Request) -> str:
    user = get_authenticated_user(request)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return user
