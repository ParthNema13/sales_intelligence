"""Research use-cases: validate inputs, persist reports, run the pipeline in the background."""
import logging

from bson import ObjectId
from fastapi import HTTPException
from pydantic import ValidationError
from pymongo.asynchronous.database import AsyncDatabase

from app.company import service as company_service
from app.company.schemas import CompanyProfile
from app.customers.schemas import CustomerProfile
from app.customers.service import get_customer_or_404, parse_object_id
from app.research import repository as repo
from app.research.llm import LLMClient
from app.research.pipeline import generate_general_research
from app.research.detailed_schemas import AgentExecution
from app.research.orchestrator import run_detailed_research
from app.research.schemas import ResearchParameters
from app.research.tools.base import ToolSet
from app.research.scoring_config import load_fit_weights
from app.config import get_settings
from app.utils.serialize import to_jsonable
from app.utils.time import utcnow

log = logging.getLogger("research")


def _problem(status: int, code: str, message: str, **extra) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message, **extra})


async def _prepare(db: AsyncDatabase, user: dict, customer_id: str, require_signal: bool = True):
    """Shared validation for both research types. Returns (customer doc, company profile, customer profile)."""
    ws = user["workspace_id"]
    customer = await get_customer_or_404(db, ws, customer_id)  # tenant check happens here

    company_doc = await company_service.get_company_document(db, ws)
    try:
        company = company_service.parse_profile(company_doc)
    except ValidationError:
        raise _problem(422, "company_invalid", "Your stored company configuration is invalid. Review it on the Company Information page.")
    if not company.ready_for_research:
        raise _problem(422, "company_not_configured",
                       "Complete your company configuration first: research needs at least one product and one subscription plan.",
                       gaps=company.configuration_gaps())

    try:
        profile = CustomerProfile.from_customer_doc(customer)
    except ValidationError:
        raise _problem(422, "customer_data_invalid", "This customer's stored profile data is invalid.")
    if require_signal and not profile.has_research_signal:
        raise _problem(422, "customer_not_enriched",
                       "There is no company information for this customer yet. Add details or run enrichment before researching.")
    return customer, company, profile


async def create_report(db: AsyncDatabase, user: dict, customer_id: str,
                        params: ResearchParameters | None, refreshed_from: ObjectId | None = None) -> dict:
    ws = user["workspace_id"]
    customer, company, profile = await _prepare(db, user, customer_id)

    if await repo.active_report_exists(db, ws, customer["_id"], "general"):
        raise _problem(409, "research_in_progress", "General research is already running for this customer.")

    params = params or ResearchParameters()
    enrichment = customer.get("enrichment_status") or {}
    now = utcnow()
    doc = {
        "_id": ObjectId(),
        "report_reference_id": await repo.next_reference(db, ws, "report", "RPT"),
        "workspace_id": ws,
        "customer_id": customer["_id"],
        "customer_reference_id": customer.get("customer_reference_id"),
        "customer_name": customer.get("company_name"),
        "research_type": "general",
        "research_status": "pending",
        "current_stage": "queued",
        "parameters": params.model_dump(),
        "scoring_weights": load_fit_weights(),
        # Immutable record of exactly what the report was based on.
        "input_snapshot": {
            "company": company.model_dump(mode="json"),
            "customer": profile.model_dump(mode="json"),
            "enrichment_provider": enrichment.get("provider"),
            "enrichment_date": to_jsonable(enrichment.get("enriched_at")),
            "is_sample_data": bool(customer.get("is_sample_data")),
            "captured_at": now,
        },
        "product_matches": [],
        "recommended_products": [],
        "subscription_recommendation": None,
        "fit_score": None,
        "final_report": None,
        "llm": None,
        "refreshed_from": refreshed_from,
        "error": None,
        "created_at": now,
        "completed_at": None,
    }
    await repo.insert_report(db, doc)
    return doc


async def run_report(db: AsyncDatabase, workspace_id, report_id: ObjectId, llm: LLMClient | None) -> None:
    """Background task. Never raises: failures are recorded on the report."""
    try:
        doc = await repo.find_report(db, workspace_id, report_id)
        if doc is None:
            return
        await repo.update_report(db, workspace_id, report_id, {"research_status": "processing", "current_stage": "starting"})
        snap = doc["input_snapshot"]
        company = CompanyProfile.model_validate(snap["company"])
        customer = CustomerProfile.model_validate(snap["customer"])
        params = ResearchParameters.model_validate(doc["parameters"])
        meta = {"enrichment_provider": snap.get("enrichment_provider"), "is_sample_data": snap.get("is_sample_data")}

        async def on_stage(stage: str) -> None:
            await repo.update_report(db, workspace_id, report_id, {"current_stage": stage})

        result = await generate_general_research(company, customer, params, meta, llm=llm,
                                                 weights=doc["scoring_weights"], on_stage=on_stage)
        await repo.update_report(db, workspace_id, report_id, {
            **result, "research_status": "completed", "current_stage": "completed", "completed_at": utcnow(),
        })
    except Exception as exc:  # noqa: BLE001 - recorded on the report instead of lost
        log.exception("General research failed for report %s", report_id)
        try:
            await repo.update_report(db, workspace_id, report_id, {
                "research_status": "failed", "current_stage": "failed", "completed_at": utcnow(),
                "error": f"Research generation failed ({type(exc).__name__}). Try again; if it persists, check the server log.",
            })
        except Exception:  # noqa: BLE001
            log.exception("Could not record failure for report %s", report_id)


async def get_report_or_404(db: AsyncDatabase, workspace_id, report_id: str) -> dict:
    doc = await repo.find_report(db, workspace_id, parse_object_id(report_id))
    if doc is None:
        raise HTTPException(404, "Report not found")
    return doc


def status_view(doc: dict) -> dict:
    status = doc["research_status"]
    agents = [{"agent": a.get("agent"), "status": a.get("status"), "duration_ms": a.get("duration_ms"),
               "findings_count": a.get("findings_count")} for a in doc.get("agent_executions") or []]
    return to_jsonable({
        "report_id": doc["_id"], "report_reference_id": doc.get("report_reference_id"),
        "research_type": doc.get("research_type"), "job_id": doc.get("job_id"),
        "customer_id": doc.get("customer_id"), "status": status,
        "current_stage": doc.get("current_stage"),
        "progress": doc.get("progress", 100 if status == "completed" else 0), "agents": agents,
        "error": doc.get("error"), "created_at": doc.get("created_at"), "completed_at": doc.get("completed_at"),
    })


# ---------------- detailed (multi-agent) research ----------------
async def create_detailed(db: AsyncDatabase, user: dict, customer_id: str, use_ai: bool, toolset: ToolSet,
                          refreshed_from: ObjectId | None = None) -> tuple[dict, dict]:
    ws = user["workspace_id"]
    customer, company, profile = await _prepare(db, user, customer_id, require_signal=False)
    if not (profile.has_research_signal or profile.domain):
        raise _problem(422, "customer_not_enriched",
                       "Detailed research needs at least a website or some company information for this customer.")
    if toolset.mode == "none":
        raise _problem(422, "research_tools_unavailable",
                       "No research tools are available: website analysis is disabled and no search provider is configured.",
                       notes=toolset.notes)
    if await repo.active_report_exists(db, ws, customer["_id"], "detailed"):
        raise _problem(409, "research_in_progress", "Detailed research is already running for this customer.")

    enrichment = customer.get("enrichment_status") or {}
    now = utcnow()
    report_id, job_id = ObjectId(), ObjectId()
    report = {
        "_id": report_id, "job_id": job_id,
        "report_reference_id": await repo.next_reference(db, ws, "report", "RPT"),
        "workspace_id": ws, "customer_id": customer["_id"],
        "customer_reference_id": customer.get("customer_reference_id"), "customer_name": customer.get("company_name"),
        "research_type": "detailed", "research_status": "pending", "current_stage": "queued", "progress": 0,
        "parameters": {"use_ai": use_ai}, "tools": toolset.describe(), "agent_executions": [],
        "input_snapshot": {
            "company": company.model_dump(mode="json"), "customer": profile.model_dump(mode="json"),
            "enrichment_provider": enrichment.get("provider"), "is_sample_data": bool(customer.get("is_sample_data")),
            "captured_at": now,
        },
        "findings": [], "sources": [], "conflicts": [], "opportunities": [], "product_matches": [], "recommended_products": [],
        "subscription_recommendation": None, "fit_score": None, "final_report": None, "llm": None, "simulated": toolset.simulated,
        "refreshed_from": refreshed_from, "error": None, "created_at": now, "completed_at": None,
    }
    job = {"_id": job_id, "workspace_id": ws, "customer_id": customer["_id"], "report_id": report_id,
           "research_type": "detailed", "status": "pending", "current_stage": "queued", "progress": 0, "error": None,
           "created_at": now, "started_at": None, "completed_at": None}
    await repo.insert_report(db, report)
    await repo.insert_job(db, job)
    return report, job


async def run_detailed_job(db: AsyncDatabase, workspace_id, job_id: ObjectId, llm: LLMClient | None, toolset: ToolSet) -> None:
    """Background entry point (a separate worker process could call this same function by job id).
    Never raises: failures are recorded on the job and the report."""
    report_id = None
    try:
        job = await repo.find_job(db, workspace_id, job_id)
        if job is None:
            return
        report_id = job["report_id"]
        report = await repo.find_report(db, workspace_id, report_id)
        if report is None:
            return
        await repo.update_job(db, workspace_id, job_id, {"status": "processing", "started_at": utcnow()})
        await repo.update_report(db, workspace_id, report_id, {"research_status": "processing", "current_stage": "starting"})
        snap = report["input_snapshot"]
        company = CompanyProfile.model_validate(snap["company"])
        customer = CustomerProfile.model_validate(snap["customer"])
        settings = get_settings()

        async def on_progress(stage: str, pct: int, agents: list[dict]) -> None:
            await repo.update_report(db, workspace_id, report_id, {"current_stage": stage, "progress": pct, "agent_executions": agents})
            await repo.update_job(db, workspace_id, job_id, {"current_stage": stage, "progress": pct})

        result = await run_detailed_research(
            company, customer, llm=llm, toolset=toolset, use_ai=bool(report["parameters"].get("use_ai", True)),
            on_progress=on_progress, agent_timeout=settings.research_agent_timeout_seconds,
            max_searches=settings.research_max_searches, max_fetches=settings.research_max_fetches)
        done = utcnow()
        await repo.update_report(db, workspace_id, report_id, {**result, "research_status": "completed", "current_stage": "completed",
                                                              "progress": 100, "completed_at": done})
        await repo.update_job(db, workspace_id, job_id, {"status": "completed", "current_stage": "completed", "progress": 100, "completed_at": done})
    except Exception as exc:  # noqa: BLE001
        log.exception("Detailed research failed for job %s", job_id)
        fields = {"current_stage": "failed", "completed_at": utcnow(),
                  "error": f"Research generation failed ({type(exc).__name__}). Try again; if it persists, check the server log."}
        try:
            if report_id:
                await repo.update_report(db, workspace_id, report_id, {**fields, "research_status": "failed"})
            await repo.update_job(db, workspace_id, job_id, {**fields, "status": "failed"})
        except Exception:  # noqa: BLE001
            log.exception("Could not record failure for job %s", job_id)


async def get_job_or_404(db: AsyncDatabase, workspace_id, job_id: str) -> dict:
    job = await repo.find_job(db, workspace_id, parse_object_id(job_id))
    if job is None:
        raise HTTPException(404, "Job not found")
    return job


def job_view(job: dict) -> dict:
    out = to_jsonable(job)
    out["id"] = out.pop("_id")
    out.pop("workspace_id", None)
    return out


def full_view(doc: dict) -> dict:
    out = to_jsonable(doc)
    out["id"] = out.pop("_id")
    out.pop("workspace_id", None)
    return out


async def history(db: AsyncDatabase, workspace_id, customer_id: str) -> list[dict]:
    customer = await get_customer_or_404(db, workspace_id, customer_id)
    rows = await repo.list_reports(db, workspace_id, customer["_id"])
    out = []
    for r in rows:
        v = to_jsonable(r)
        out.append({
            "id": v["_id"], "report_reference_id": v.get("report_reference_id"),
            "research_type": v.get("research_type"), "status": v.get("research_status"),
            "current_stage": v.get("current_stage"), "error": v.get("error"),
            "created_at": v.get("created_at"), "completed_at": v.get("completed_at"),
            "refreshed_from": v.get("refreshed_from"), "progress": v.get("progress"), "simulated": bool(v.get("simulated")),
            "fit_overall": (v.get("fit_score") or {}).get("overall"),
            "fit_band": (v.get("fit_score") or {}).get("band"),
            "confidence": (v.get("fit_score") or {}).get("confidence"),
            "recommended_plan": (v.get("subscription_recommendation") or {}).get("plan_name"),
            "plan_provisional": (v.get("subscription_recommendation") or {}).get("provisional"),
            "recommended_products": v.get("recommended_products", []),
        })
    return out


def summary_row(d: dict) -> dict:
    v = to_jsonable(d)
    fit = v.get("fit_score") or {}
    sub = v.get("subscription_recommendation") or {}
    return {"id": v["_id"], "report_reference_id": v.get("report_reference_id"), "customer_id": v.get("customer_id"),
            "customer_name": v.get("customer_name"), "research_type": v.get("research_type"),
            "status": v.get("research_status"), "current_stage": v.get("current_stage"),
            "fit_overall": fit.get("overall"), "fit_band": fit.get("band"),
            "recommended_plan": sub.get("plan_name"), "simulated": bool(v.get("simulated")), "created_at": v.get("created_at")}
