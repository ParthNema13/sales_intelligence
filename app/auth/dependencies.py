"""Auth dependency used by every protected route.

It (1) validates the JWT cookie, (2) enforces CSRF on state-changing requests,
and (3) loads the user from MongoDB. The workspace_id used for tenant isolation
always comes from that database record, never from the request.
"""
import hmac
from typing import Annotated

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import Depends, HTTPException, Request
from pymongo.asynchronous.database import AsyncDatabase

from app.auth.service import AUTH_COOKIE, decode_access_token
from app.database import get_db

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


async def get_current_user(request: Request, db: AsyncDatabase = Depends(get_db)) -> dict:
    unauthorized = HTTPException(status_code=401, detail="Not authenticated")

    token = request.cookies.get(AUTH_COOKIE)
    if not token:
        raise unauthorized
    payload = decode_access_token(token)
    if payload is None:
        raise unauthorized

    if request.method not in SAFE_METHODS:
        header = request.headers.get("X-CSRF-Token", "")
        if not hmac.compare_digest(header.encode(), str(payload["csrf"]).encode()):
            raise HTTPException(status_code=403, detail="CSRF validation failed")

    try:
        user_id = ObjectId(payload["sub"])
    except (InvalidId, TypeError):
        raise unauthorized

    user = await db.users.find_one({"_id": user_id})
    if user is None:
        raise unauthorized
    return user


CurrentUser = Annotated[dict, Depends(get_current_user)]
Database = Annotated[AsyncDatabase, Depends(get_db)]
