import asyncio
import uuid
from pathlib import Path

from bson import ObjectId
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.auth.dependencies import CurrentUser, Database
from app.company import service
from app.company.extraction import extract_profile, extract_text, missing_fields
from app.company.schemas import CompanyProfile
from app.config import BASE_DIR, get_settings
from app.research.interpreter import AIError
from app.research.llm import LLMClient, get_llm_client
from app.utils.time import utcnow

router = APIRouter(prefix="/api/company", tags=["company"])
SUPPORTED = {".pdf", ".docx"}


@router.get("")
async def get_company(user: CurrentUser, db: Database):
    return service.describe(await service.get_company_document(db, user["workspace_id"]))


@router.put("")
async def save_company(body: CompanyProfile, user: CurrentUser, db: Database):
    """Saves the whole company profile (manual form or reviewed extraction)."""
    ws = user["workspace_id"]
    current = await service.get_company_document(db, ws)
    data = body.model_dump(mode="json")
    data["company_name"] = data["company_name"].strip() or current.get("company_name") or ""
    data["config_source"] = "user_confirmed"
    data["updated_at"] = utcnow()
    await db.companies.update_one({"_id": ws}, {"$set": data})
    return service.describe(await service.get_company_document(db, ws))


@router.post("/upload", status_code=201)
async def upload_company_document(user: CurrentUser, db: Database, file: UploadFile = File(...),
                                  llm: LLMClient | None = Depends(get_llm_client)):
    """Extracts a DRAFT profile. Nothing is saved until the user reviews it and calls PUT /api/company."""
    settings = get_settings()
    ext = Path(file.filename or "").suffix.lower()
    if ext not in SUPPORTED:
        raise HTTPException(415, "Upload a PDF or DOCX file")
    limit = settings.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"The file is larger than {settings.max_upload_mb} MB")
    if not data:
        raise HTTPException(422, "The file is empty")
    if llm is None:
        raise HTTPException(503, detail={"code": "llm_not_configured", "message":
                            "Document extraction needs an AI model. Set LLM_PROVIDER, LLM_API_KEY and LLM_MODEL in .env, "
                            "or fill in the form manually."})

    folder = BASE_DIR / settings.upload_dir / str(user["workspace_id"])
    folder.mkdir(parents=True, exist_ok=True)
    stored = folder / f"{uuid.uuid4().hex}{ext}"  # generated name: the user's filename is never used on disk
    stored.write_bytes(data)
    try:
        text = await asyncio.to_thread(extract_text, stored, ext)
    except Exception:  # noqa: BLE001 - corrupt or encrypted files
        raise HTTPException(422, "The file could not be read. Is it a valid, unencrypted PDF or DOCX?")
    if len(text.strip()) < 200:
        raise HTTPException(422, "This document has too little selectable text. Scanned PDFs need OCR, which is not "
                                 "supported; fill in the form instead.")
    try:
        draft, notes = await extract_profile(llm, text)
    except AIError as exc:
        raise HTTPException(422, f"The AI could not extract a valid profile ({exc}). Try again or fill in the form.")

    doc_id = ObjectId()
    await db.company_documents.insert_one({
        "_id": doc_id, "workspace_id": user["workspace_id"], "original_filename": file.filename,
        "storage_path": str(stored.relative_to(BASE_DIR)), "file_type": ext[1:],
        "processing_status": "extracted", "extracted_profile": draft.model_dump(mode="json"),
        "notes": notes, "created_at": utcnow(),
    })
    return {"document_id": str(doc_id), "draft": draft.model_dump(mode="json"), "notes": notes,
            "missing": missing_fields(draft)}
