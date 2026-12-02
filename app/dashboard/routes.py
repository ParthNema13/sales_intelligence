from fastapi import APIRouter

from app.auth.dependencies import CurrentUser, Database
from app.dashboard import service

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("")
async def dashboard(user: CurrentUser, db: Database):
    # workspace_id comes from the authenticated user's DB record, never from the client.
    return await service.get_dashboard(db, user["workspace_id"])
