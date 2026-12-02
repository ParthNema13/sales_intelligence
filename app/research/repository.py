"""All research-related database access. Every query is scoped by workspace_id."""
from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from app.utils.time import utcnow

ACTIVE = ["pending", "processing"]


async def next_reference(db: AsyncDatabase, workspace_id, name: str, prefix: str, start: int = 10000) -> str:
    """Per-workspace sequential reference such as RPT-10001 (atomic via $inc)."""
    doc = await db.counters.find_one_and_update(
        {"workspace_id": workspace_id, "name": name},
        {"$inc": {"seq": 1}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    return f"{prefix}-{start + doc['seq']}"


async def insert_report(db: AsyncDatabase, doc: dict) -> None:
    await db.research_reports.insert_one(doc)


async def find_report(db: AsyncDatabase, workspace_id, report_id: ObjectId) -> dict | None:
    return await db.research_reports.find_one({"_id": report_id, "workspace_id": workspace_id})


async def update_report(db: AsyncDatabase, workspace_id, report_id: ObjectId, fields: dict) -> None:
    await db.research_reports.update_one({"_id": report_id, "workspace_id": workspace_id}, {"$set": fields})


async def active_report_exists(db: AsyncDatabase, workspace_id, customer_id: ObjectId, research_type: str = "general") -> bool:
    found = await db.research_reports.find_one(
        {"workspace_id": workspace_id, "customer_id": customer_id, "research_type": research_type,
         "research_status": {"$in": ACTIVE}}, {"_id": 1})
    return found is not None


async def list_reports(db: AsyncDatabase, workspace_id, customer_id: ObjectId, limit: int = 50) -> list[dict]:
    projection = {"report_reference_id": 1, "research_type": 1, "research_status": 1, "current_stage": 1,
                  "created_at": 1, "completed_at": 1, "refreshed_from": 1, "error": 1,
                  "fit_score.overall": 1, "fit_score.band": 1, "fit_score.confidence": 1, "progress": 1, "simulated": 1,
                  "subscription_recommendation.plan_name": 1, "subscription_recommendation.provisional": 1,
                  "recommended_products": 1}
    return await (db.research_reports
                  .find({"workspace_id": workspace_id, "customer_id": customer_id}, projection)
                  .sort("created_at", -1).limit(limit).to_list(limit))


async def fail_stale_reports(db: AsyncDatabase) -> int:
    """Reports left pending/processing by a server restart can never finish; mark them failed."""
    fields = {"current_stage": "interrupted", "error": "Interrupted by a server restart. Run the research again.",
              "completed_at": utcnow()}
    res = await db.research_reports.update_many({"research_status": {"$in": ACTIVE}}, {"$set": {**fields, "research_status": "failed"}})
    await db.research_jobs.update_many({"status": {"$in": ACTIVE}}, {"$set": {**fields, "status": "failed"}})
    return res.modified_count


# ---- research jobs: one per detailed run; the unit a background worker would claim ----
async def insert_job(db: AsyncDatabase, doc: dict) -> None:
    await db.research_jobs.insert_one(doc)


async def find_job(db: AsyncDatabase, workspace_id, job_id: ObjectId) -> dict | None:
    return await db.research_jobs.find_one({"_id": job_id, "workspace_id": workspace_id})


async def update_job(db: AsyncDatabase, workspace_id, job_id: ObjectId, fields: dict) -> None:
    await db.research_jobs.update_one({"_id": job_id, "workspace_id": workspace_id}, {"$set": fields})
