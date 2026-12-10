import base64
import hashlib
import hmac
import time
import uuid

from fastapi import HTTPException, Request, status

from app.config import settings


SESSION_COOKIE = "aetherops_session"


def create_session_token(user_id: str, issued_at: int | None = None) -> str:
    timestamp = issued_at or int(time.time())
    payload = f"{user_id}.{timestamp}"
    digest = hmac.new(
        settings.session_secret.encode(),
        payload.encode(),
        hashlib.sha256,
    ).digest()
    signature = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return f"{payload}.{signature}"


def get_session_user_id(request: Request) -> str | None:
    authorization = request.headers.get("authorization", "")
    token = (
        authorization.removeprefix("Bearer ").strip()
        if authorization.startswith("Bearer ")
        else request.cookies.get(SESSION_COOKIE)
    )
    if not token:
        return None

    try:
        user_id, timestamp_text, signature = token.split(".", 2)
        user_id = str(uuid.UUID(user_id))
        timestamp = int(timestamp_text)
    except (ValueError, AttributeError):
        return None

    now = int(time.time())
    if timestamp > now or now - timestamp > settings.session_ttl_seconds:
        return None

    expected = create_session_token(user_id, timestamp).rsplit(".", 1)[1]
    if not hmac.compare_digest(signature, expected):
        return None
    return user_id


def require_guest_session(request: Request) -> str:
    user_id = get_session_user_id(request)
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Create a guest session at POST /auth/guest first",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user_id
