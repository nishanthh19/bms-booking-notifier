from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel
from app.auth import (
    SESSION_COOKIE_NAME,
    SESSION_MAX_AGE_SECONDS,
    create_session_token,
    get_authenticated_user,
    verify_credentials,
)
from app.config import settings

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


@router.get("/me")
def get_me(request: Request):
    user = get_authenticated_user(request)
    return {
        "authenticated": bool(user),
        "username": user,
        "sync_remote_url": settings.SYNC_REMOTE_URL,
    }


@router.post("/login")
def login(payload: LoginRequest, response: Response, request: Request):
    if not verify_credentials(payload.username, payload.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    token = create_session_token(settings.AUTH_USERNAME)
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=is_https,
        max_age=SESSION_MAX_AGE_SECONDS,
        path="/",
    )
    return {"authenticated": True, "username": settings.AUTH_USERNAME}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"authenticated": False}
