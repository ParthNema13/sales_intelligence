from fastapi import APIRouter, HTTPException, Response, status

from app.auth import service
from app.auth.dependencies import CurrentUser, Database
from app.auth.schemas import LoginRequest, RegisterRequest, UserPublic
from app.config import get_settings

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _cookie_args(httponly: bool) -> dict:
    s = get_settings()
    return {
        "httponly": httponly,
        "secure": s.secure_cookies,
        "samesite": s.cookie_samesite,
        "path": "/",
    }


def _set_session_cookies(response: Response, user_id: str) -> None:
    s = get_settings()
    token, csrf = service.create_access_token(user_id)
    max_age = s.access_token_expire_minutes * 60
    # The JWT is HttpOnly: JavaScript can never read it (XSS-safe).
    response.set_cookie(service.AUTH_COOKIE, token, max_age=max_age, **_cookie_args(True))
    # The CSRF token must be readable so the frontend can send it as a header.
    response.set_cookie(service.CSRF_COOKIE, csrf, max_age=max_age, **_cookie_args(False))


@router.post("/register", response_model=UserPublic, status_code=status.HTTP_201_CREATED)
async def register(data: RegisterRequest, response: Response, db: Database):
    try:
        user = await service.register_user(db, data)
    except service.EmailAlreadyRegistered:
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    _set_session_cookies(response, str(user["_id"]))
    return await service.to_public_user(db, user)


@router.post("/login", response_model=UserPublic)
async def login(data: LoginRequest, response: Response, db: Database):
    try:
        user = await service.authenticate_user(db, data.email, data.password)
    except service.InvalidCredentials:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    _set_session_cookies(response, str(user["_id"]))
    return await service.to_public_user(db, user)


@router.post("/logout")
async def logout(response: Response):
    # Deliberately needs no valid session: it must always be able to clear cookies,
    # including broken or expired ones.
    response.delete_cookie(service.AUTH_COOKIE, **_cookie_args(True))
    response.delete_cookie(service.CSRF_COOKIE, **_cookie_args(False))
    return {"message": "Logged out"}


@router.get("/me", response_model=UserPublic)
async def me(user: CurrentUser, db: Database):
    return await service.to_public_user(db, user)
