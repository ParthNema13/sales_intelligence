from datetime import datetime
from typing import Any

from bson import ObjectId

from app.utils.time import iso


def to_jsonable(value: Any) -> Any:
    """Recursively convert Mongo documents (ObjectId, datetime) to JSON-safe values."""
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, datetime):
        return iso(value)
    if isinstance(value, dict):
        return {k: to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(v) for v in value]
    return value
