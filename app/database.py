"""MongoDB connection (PyMongo Async) and index definitions."""
from pymongo import ASCENDING, DESCENDING, AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase

from app.config import get_settings


class _Mongo:
    client: AsyncMongoClient | None = None
    db: AsyncDatabase | None = None


_mongo = _Mongo()


async def connect_to_mongo() -> None:
    settings = get_settings()
    # tz_aware=True so datetimes read back from MongoDB carry UTC tzinfo.
    _mongo.client = AsyncMongoClient(
        settings.mongodb_uri, tz_aware=True, serverSelectionTimeoutMS=5000
    )
    _mongo.db = _mongo.client[settings.mongodb_db_name]
    await _mongo.client.admin.command("ping")  # fail fast if MongoDB is unreachable
    await ensure_indexes(_mongo.db)


async def close_mongo() -> None:
    if _mongo.client is not None:
        await _mongo.client.close()
        _mongo.client = None
        _mongo.db = None


def get_db() -> AsyncDatabase:
    """FastAPI dependency returning the database handle."""
    if _mongo.db is None:
        raise RuntimeError("Database is not connected")
    return _mongo.db


async def ensure_indexes(db: AsyncDatabase) -> None:
    """Idempotent: safe to run on every startup.

    Every tenant-owned collection is indexed with workspace_id first, because every
    query against them is workspace-scoped.
    """
    ws_recent = [("workspace_id", ASCENDING), ("created_at", DESCENDING)]
    ws_customer_recent = [
        ("workspace_id", ASCENDING),
        ("customer_id", ASCENDING),
        ("created_at", DESCENDING),
    ]

    await db.users.create_index("email", unique=True)
    await db.users.create_index("workspace_id")

    # Reference IDs (CUS-10001, ...) are unique *within* a workspace: each
    # workspace has its own counter, so two tenants can both own CUS-10001.
    await db.customers.create_index(
        [("workspace_id", ASCENDING), ("customer_reference_id", ASCENDING)], unique=True
    )
    await db.customers.create_index(ws_recent)
    await db.customers.create_index([("workspace_id", ASCENDING), ("domain", ASCENDING)])

    await db.company_documents.create_index(ws_recent)

    await db.research_reports.create_index(
        [("workspace_id", ASCENDING), ("report_reference_id", ASCENDING)], unique=True
    )
    await db.research_reports.create_index(ws_customer_recent)
    await db.research_reports.create_index(
        [
            ("workspace_id", ASCENDING),
            ("research_type", ASCENDING),
            ("research_status", ASCENDING),
        ]
    )

    await db.research_jobs.create_index([("workspace_id", ASCENDING), ("status", ASCENDING)])
    await db.research_jobs.create_index(ws_customer_recent)

    await db.outreach_drafts.create_index(ws_customer_recent)
    await db.outreach_drafts.create_index(ws_recent)

    await db.counters.create_index(
        [("workspace_id", ASCENDING), ("name", ASCENDING)], unique=True
    )
