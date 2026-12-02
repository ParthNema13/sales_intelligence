from fastapi import APIRouter, BackgroundTasks, Depends, Query

from app.auth.dependencies import CurrentUser, Database
from app.research import service
from app.research.llm import LLMClient, get_llm_client
from app.research.schemas import CreateResearchRequest, DetailedResearchRequest, ResearchParameters
from app.research.scoring_config import FIT_DIMENSIONS, load_fit_weights
from app.research.tools.base import ToolSet
from app.research.tools.factory import get_research_tools

router = APIRouter(tags=["research"])


@router.get("/api/research/parameters")
async def research_parameters(user: CurrentUser, llm: LLMClient | None = Depends(get_llm_client),
                              tools: ToolSet = Depends(get_research_tools)):
    """Default research configuration, effective fit-score weights, and what AI/tools are available."""
    return {"defaults": ResearchParameters().model_dump(), "dimensions": FIT_DIMENSIONS,
            "weights": load_fit_weights(), "ai_available": llm is not None, "tools": tools.describe()}


@router.post("/api/customers/{customer_id}/detailed-research", status_code=202)
async def run_detailed_research_route(customer_id: str, user: CurrentUser, db: Database, background: BackgroundTasks,
                                      body: DetailedResearchRequest | None = None,
                                      llm: LLMClient | None = Depends(get_llm_client),
                                      tools: ToolSet = Depends(get_research_tools)):
    report, job = await service.create_detailed(db, user, customer_id, body.use_ai if body else True, tools)
    background.add_task(service.run_detailed_job, db, user["workspace_id"], job["_id"], llm, tools)
    return service.status_view(report)


@router.get("/api/research/jobs/{job_id}")
async def get_job(job_id: str, user: CurrentUser, db: Database):
    return service.job_view(await service.get_job_or_404(db, user["workspace_id"], job_id))


@router.post("/api/customers/{customer_id}/general-research", status_code=202)
async def run_general_research(customer_id: str, user: CurrentUser, db: Database, background: BackgroundTasks,
                               body: CreateResearchRequest | None = None,
                               llm: LLMClient | None = Depends(get_llm_client)):
    doc = await service.create_report(db, user, customer_id, body.parameters if body else None)
    background.add_task(service.run_report, db, user["workspace_id"], doc["_id"], llm)
    return service.status_view(doc)


@router.get("/api/customers/{customer_id}/research-history")
async def research_history(customer_id: str, user: CurrentUser, db: Database):
    return {"items": await service.history(db, user["workspace_id"], customer_id)}


@router.get("/api/research/{report_id}")
async def get_report(report_id: str, user: CurrentUser, db: Database):
    return service.full_view(await service.get_report_or_404(db, user["workspace_id"], report_id))


@router.get("/api/research/{report_id}/status")
async def get_status(report_id: str, user: CurrentUser, db: Database):
    return service.status_view(await service.get_report_or_404(db, user["workspace_id"], report_id))


@router.post("/api/research/{report_id}/refresh", status_code=202)
async def refresh_research(report_id: str, user: CurrentUser, db: Database, background: BackgroundTasks,
                           llm: LLMClient | None = Depends(get_llm_client),
                           tools: ToolSet = Depends(get_research_tools)):
    """Creates a NEW report from current data with the same parameters; the old one is kept."""
    old = await service.get_report_or_404(db, user["workspace_id"], report_id)
    if old.get("research_type") == "detailed":
        report, job = await service.create_detailed(db, user, str(old["customer_id"]), bool(old["parameters"].get("use_ai", True)),
                                                    tools, refreshed_from=old["_id"])
        background.add_task(service.run_detailed_job, db, user["workspace_id"], job["_id"], llm, tools)
        return service.status_view(report)
    doc = await service.create_report(db, user, str(old["customer_id"]),
                                      ResearchParameters.model_validate(old["parameters"]),
                                      refreshed_from=old["_id"])
    background.add_task(service.run_report, db, user["workspace_id"], doc["_id"], llm)
    return service.status_view(doc)


@router.get("/api/research")
async def list_research(user: CurrentUser, db: Database, limit: int = Query(100, ge=1, le=200)):
    docs = await db.research_reports.find({"workspace_id": user["workspace_id"]}).sort("created_at", -1) \
        .limit(limit).to_list(limit)
    return {"items": [service.summary_row(d) for d in docs]}
