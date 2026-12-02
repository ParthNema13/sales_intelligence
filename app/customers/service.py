import re

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException
from pymongo.asynchronous.database import AsyncDatabase

from app.customers.enrichment import EnrichmentResult  # noqa: F401 (type reference for providers)
from app.customers.schemas import CustomerCreate, CustomerUpdate
from app.research.repository import next_reference
from app.utils.serialize import to_jsonable
from app.utils.time import utcnow


def parse_object_id(value: str) -> ObjectId:
    """Malformed ids get the same 404 as unknown ones (no information leak)."""
    try:
        return ObjectId(value)
    except (InvalidId, TypeError):
        raise HTTPException(404, "Not found")


async def get_customer_or_404(db: AsyncDatabase, workspace_id, customer_id: str) -> dict:
    # Tenant isolation: the workspace filter is part of the query itself, so another
    # workspace's customer is indistinguishable from a missing one.
    doc = await db.customers.find_one(
        {"_id": parse_object_id(customer_id), "workspace_id": workspace_id}
    )
    if doc is None:
        raise HTTPException(404, "Customer not found")
    return doc


def present(doc: dict) -> dict:
    out = to_jsonable(doc)
    out["id"] = out.pop("_id")
    out.pop("workspace_id", None)
    return out


async def list_customers(db: AsyncDatabase, workspace_id, q: str | None, limit: int = 100) -> list[dict]:
    query: dict = {"workspace_id": workspace_id}
    if q:
        pattern = {"$regex": re.escape(q.strip()), "$options": "i"}
        query["$or"] = [{"company_name": pattern}, {"domain": pattern}, {"customer_reference_id": pattern}]
    docs = await db.customers.find(query).sort("created_at", -1).limit(limit).to_list(limit)
    return [present(d) for d in docs]


DOMAIN_RE = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$")


def normalize_domain(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    s = value.strip().lower()
    s = re.sub(r"^https?://", "", s).split("/")[0].split(":")[0].removeprefix("www.")
    if not DOMAIN_RE.match(s):
        raise HTTPException(422, "Enter a valid domain such as example.com")
    return s


async def _assert_domain_free(db: AsyncDatabase, ws, domain: str | None, exclude_id=None) -> None:
    if not domain:
        return
    query = {"workspace_id": ws, "domain": domain}
    if exclude_id is not None:
        query["_id"] = {"$ne": exclude_id}
    if await db.customers.find_one(query, {"_id": 1}):
        raise HTTPException(409, "A customer with this domain already exists")


async def create_customer(db: AsyncDatabase, ws, data: CustomerCreate) -> dict:
    domain = normalize_domain(data.domain)
    await _assert_domain_free(db, ws, domain)
    now = utcnow()
    info = {"headquarters_country": data.country.strip()} if data.country and data.country.strip() else {}
    doc = {
        "_id": ObjectId(), "customer_reference_id": await next_reference(db, ws, "customer", "CUS"),
        "workspace_id": ws, "company_name": data.company_name.strip(), "domain": domain,
        "external_company_id": (data.external_company_id or "").strip() or None,
        "notes": (data.notes or "").strip() or None, "basic_information": info, "is_sample_data": False,
        "enrichment_status": {"status": "not_run"}, "created_at": now, "updated_at": now,
    }
    await db.customers.insert_one(doc)
    return doc


async def update_customer(db: AsyncDatabase, ws, customer_id: str, data: CustomerUpdate) -> dict:
    cust = await get_customer_or_404(db, ws, customer_id)
    changes = data.model_dump(exclude_unset=True)
    basic = changes.pop("basic_information", None) or {}
    sets: dict = {"updated_at": utcnow()}
    if "domain" in changes:
        changes["domain"] = normalize_domain(changes["domain"])
        await _assert_domain_free(db, ws, changes["domain"], exclude_id=cust["_id"])
    for key, value in changes.items():
        if key == "company_name" and value is None:
            continue
        sets[key] = value.strip() if isinstance(value, str) else value
    for key, value in basic.items():
        sets[f"basic_information.{key}"] = value
    await db.customers.update_one({"_id": cust["_id"], "workspace_id": ws}, {"$set": sets})
    return await get_customer_or_404(db, ws, customer_id)


async def delete_customer(db: AsyncDatabase, ws, customer_id: str) -> None:
    cust = await get_customer_or_404(db, ws, customer_id)
    scope = {"workspace_id": ws, "customer_id": cust["_id"]}
    await db.research_reports.delete_many(scope)
    await db.research_jobs.delete_many(scope)
    await db.outreach_drafts.delete_many(scope)
    await db.customers.delete_one({"_id": cust["_id"], "workspace_id": ws})


async def enrich_customer(db: AsyncDatabase, ws, customer_id: str, provider) -> dict:
    """Fills only EMPTY fields: anything the user typed is never overwritten."""
    cust = await get_customer_or_404(db, ws, customer_id)
    result = await provider.enrich(cust.get("company_name", ""), cust.get("domain"))
    current = cust.get("basic_information") or {}
    enriched, sets = [], {}
    for name, value in result.fields.items():
        if value in (None, "", []):
            continue
        if current.get(name) in (None, "", []):
            sets[f"basic_information.{name}"] = value
            enriched.append(name)
    unavailable = [f for f in ("description", "industry", "employee_count", "headquarters", "business_model")
                   if f not in enriched and current.get(f) in (None, "", [])]
    if enriched:
        status = "partial" if result.errors else "completed"
    else:
        status = "failed"
    sets["enrichment_status"] = {
        "status": status, "provider": provider.provider, "enriched_at": utcnow(),
        "fields_enriched": enriched, "fields_unavailable": unavailable, "sources": result.sources,
        "notes": list(dict.fromkeys(result.notes + result.errors)),
    }
    sets["updated_at"] = utcnow()
    await db.customers.update_one({"_id": cust["_id"], "workspace_id": ws}, {"$set": sets})
    return await get_customer_or_404(db, ws, customer_id)
