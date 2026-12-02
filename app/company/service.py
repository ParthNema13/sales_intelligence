from pydantic import ValidationError
from pymongo.asynchronous.database import AsyncDatabase

from app.company.schemas import CompanyProfile
from app.utils.serialize import to_jsonable


async def get_company_document(db: AsyncDatabase, workspace_id) -> dict:
    return await db.companies.find_one({"_id": workspace_id}) or {}


def parse_profile(doc: dict) -> CompanyProfile:
    """Raises pydantic.ValidationError if the stored configuration is malformed."""
    return CompanyProfile.model_validate(doc)


def describe(doc: dict) -> dict:
    try:
        profile = parse_profile(doc)
        gaps, ready, error = profile.configuration_gaps(), profile.ready_for_research, None
    except ValidationError as exc:
        gaps, ready, error = [], False, f"Stored configuration is invalid: {exc.error_count()} problem(s)."
    out = to_jsonable(doc)
    out["id"] = out.pop("_id", None)
    out["ready_for_research"] = ready
    out["configuration_gaps"] = gaps + ([error] if error else [])
    return out
