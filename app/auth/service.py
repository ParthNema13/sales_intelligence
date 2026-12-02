"""Authentication business logic: hashing, tokens, registration, login."""
import asyncio
import secrets
from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.auth.schemas import RegisterRequest, UserPublic
from app.config import get_settings
from app.utils.time import iso, utcnow

AUTH_COOKIE = "access_token"  # HttpOnly JWT
CSRF_COOKIE = "csrf_token"  # readable by JS, echoed back in the X-CSRF-Token header

_hasher = PasswordHasher()
# Verified against when the email is unknown, so response time doesn't reveal
# whether an account exists.
_DUMMY_HASH = _hasher.hash("timing-equalizer")


class EmailAlreadyRegistered(Exception):
    pass


class InvalidCredentials(Exception):
    pass


# ---------- passwords ----------
def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


# ---------- tokens ----------
def create_access_token(user_id: str) -> tuple[str, str]:
    """Returns (jwt, csrf_token). The CSRF token is embedded in the JWT, so the
    server can verify the X-CSRF-Token header without any extra storage."""
    s = get_settings()
    csrf = secrets.token_urlsafe(32)
    now = utcnow()
    payload = {
        "sub": user_id,
        "csrf": csrf,
        "iat": now,
        "exp": now + timedelta(minutes=s.access_token_expire_minutes),
    }
    return jwt.encode(payload, s.jwt_secret_key, algorithm=s.jwt_algorithm), csrf


def decode_access_token(token: str) -> dict | None:
    s = get_settings()
    try:
        return jwt.decode(
            token,
            s.jwt_secret_key,
            algorithms=[s.jwt_algorithm],
            options={"require": ["exp", "sub", "csrf"]},
        )
    except jwt.PyJWTError:
        return None


# ---------- users ----------
async def register_user(db: AsyncDatabase, data: RegisterRequest) -> dict:
    """Creates the company workspace and its first user (the workspace admin)."""
    email = data.email.lower()
    if await db.users.find_one({"email": email}, {"_id": 1}):
        raise EmailAlreadyRegistered

    now = utcnow()
    workspace_id = ObjectId()
    await db.companies.insert_one(
        {
            "_id": workspace_id,  # the workspace ID; all tenant data references it
            "company_name": data.company_name,
            "website": None,
            "company_description": None,
            "industry": None,
            "employee_count": None,
            "products": [],
            "subscription_plans": [],
            "icp": {},
            "sales_strategy": {},
            "created_at": now,
            "updated_at": now,
        }
    )

    user = {
        "_id": ObjectId(),
        "name": data.name,
        "email": email,
        # Argon2 is CPU-heavy by design; keep it off the event loop.
        "password_hash": await asyncio.to_thread(hash_password, data.password),
        "workspace_id": workspace_id,
        "role": "admin",  # first (and, in this version, only) user of a workspace
        "created_at": now,
    }
    try:
        await db.users.insert_one(user)
    except DuplicateKeyError:
        # Lost a race on the unique email index; undo the orphaned workspace.
        await db.companies.delete_one({"_id": workspace_id})
        raise EmailAlreadyRegistered
    return user


async def authenticate_user(db: AsyncDatabase, email: str, password: str) -> dict:
    user = await db.users.find_one({"email": email.lower()})
    stored_hash = user["password_hash"] if user else _DUMMY_HASH
    ok = await asyncio.to_thread(verify_password, stored_hash, password)
    if not user or not ok:
        raise InvalidCredentials
    return user


async def to_public_user(db: AsyncDatabase, user: dict) -> UserPublic:
    company = await db.companies.find_one(
        {"_id": user["workspace_id"]}, {"company_name": 1}
    )
    return UserPublic(
        id=str(user["_id"]),
        name=user["name"],
        email=user["email"],
        role=user["role"],
        workspace_id=str(user["workspace_id"]),
        company_name=(company or {}).get("company_name", ""),
        created_at=iso(user.get("created_at")),
    )
