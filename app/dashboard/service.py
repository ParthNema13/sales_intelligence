"""Dashboard aggregates. Every query is filtered by the caller's workspace_id."""
from pymongo.asynchronous.database import AsyncDatabase

from app.utils.time import iso

RECENT_LIMIT = 5


async def get_dashboard(db: AsyncDatabase, workspace_id) -> dict:
    ws = {"workspace_id": workspace_id}

    company = await db.companies.find_one({"_id": workspace_id}) or {}
    products = company.get("products") or []
    plans = company.get("subscription_plans") or []

    total_customers = await db.customers.count_documents(ws)

    async def customers_with_report(research_type: str) -> int:
        ids = await db.research_reports.distinct(
            "customer_id",
            {**ws, "research_type": research_type, "research_status": "completed"},
        )
        return len(ids)

    basic_done = await customers_with_report("general")
    detailed_done = await customers_with_report("detailed")
    active = ["pending", "processing"]
    # every research job has a report that mirrors its status, so count reports once
    pending = await db.research_reports.count_documents({**ws, "research_status": {"$in": active}})
    outreach_total = await db.outreach_drafts.count_documents(ws)

    recent_customers = await (
        db.customers.find(ws).sort("created_at", -1).limit(RECENT_LIMIT).to_list(RECENT_LIMIT)
    )
    recent_reports = await (
        db.research_reports.find(ws).sort("created_at", -1).limit(RECENT_LIMIT).to_list(RECENT_LIMIT)
    )
    recent_outreach = await (
        db.outreach_drafts.find(ws).sort("created_at", -1).limit(RECENT_LIMIT).to_list(RECENT_LIMIT)
    )

    profile_configured = bool(products)
    workflow = [
        {"key": "company", "label": "Company configuration", "complete": profile_configured},
        {"key": "customers", "label": "Add customers", "complete": total_customers > 0},
        {"key": "basic", "label": "Basic research", "complete": basic_done > 0},
        {"key": "detailed", "label": "Detailed research", "complete": detailed_done > 0},
        {"key": "outreach", "label": "Personalized outreach", "complete": outreach_total > 0},
    ]

    return {
        "company_profile": {
            "configured": profile_configured,
            "products": len(products),
            "plans": len(plans),
        },
        "stats": {
            "total_customers": total_customers,
            "basic_research_completed": basic_done,
            "detailed_research_completed": detailed_done,
            "pending_research": pending,
            "outreach_generated": outreach_total,
        },
        "workflow": workflow,
        "recent": {
            "customers": [
                {
                    "id": str(c["_id"]),
                    "reference": c.get("customer_reference_id"),
                    "company_name": c.get("company_name"),
                    "domain": c.get("domain"),
                    "created_at": iso(c.get("created_at")),
                }
                for c in recent_customers
            ],
            "reports": [
                {
                    "id": str(r["_id"]),
                    "reference": r.get("report_reference_id"),
                    "customer_id": str(r["customer_id"]) if r.get("customer_id") else None,
                    "customer_name": r.get("customer_name"),
                    "research_type": r.get("research_type"),
                    "status": r.get("research_status"),
                    "created_at": iso(r.get("created_at")),
                }
                for r in recent_reports
            ],
            "outreach": [
                {
                    "id": str(d["_id"]),
                    "customer_name": d.get("customer_name"),
                    "message_type": d.get("message_type"),
                    "status": d.get("status"),
                    "created_at": iso(d.get("created_at")),
                }
                for d in recent_outreach
            ],
        },
    }
