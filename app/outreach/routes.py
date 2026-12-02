from fastapi import APIRouter, Depends

from app.auth.dependencies import CurrentUser, Database
from app.outreach import service
from app.outreach.schemas import DraftUpdate, GenerateRequest
from app.research.llm import LLMClient, get_llm_client

router = APIRouter(tags=["outreach"])


@router.post("/api/outreach/generate", status_code=201)
async def generate(body: GenerateRequest, user: CurrentUser, db: Database,
                   llm: LLMClient | None = Depends(get_llm_client)):
    return await service.generate_draft(db, user, body, llm)


@router.get("/api/outreach/{draft_id}")
async def get_draft(draft_id: str, user: CurrentUser, db: Database):
    return service.present_draft(await service.get_draft_or_404(db, user["workspace_id"], draft_id))


@router.put("/api/outreach/{draft_id}")
async def edit_draft(draft_id: str, body: DraftUpdate, user: CurrentUser, db: Database):
    return await service.update_draft(db, user["workspace_id"], draft_id, body)


@router.post("/api/outreach/{draft_id}/approve")
async def approve(draft_id: str, user: CurrentUser, db: Database):
    return await service.approve_draft(db, user["workspace_id"], draft_id)


@router.get("/api/customers/{customer_id}/outreach-history")
async def outreach_history(customer_id: str, user: CurrentUser, db: Database):
    return {"items": await service.history(db, user["workspace_id"], customer_id)}
