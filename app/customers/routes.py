from fastapi import APIRouter, Depends, Query

from app.auth.dependencies import CurrentUser, Database
from app.customers import service
from app.customers.enrichment import get_enrichment_provider
from app.customers.schemas import CustomerCreate, CustomerUpdate

router = APIRouter(prefix="/api/customers", tags=["customers"])


@router.get("")
async def list_customers(user: CurrentUser, db: Database, q: str | None = Query(None, max_length=100)):
    return {"items": await service.list_customers(db, user["workspace_id"], q)}


@router.post("", status_code=201)
async def create_customer(body: CustomerCreate, user: CurrentUser, db: Database):
    return service.present(await service.create_customer(db, user["workspace_id"], body))


@router.get("/{customer_id}")
async def get_customer(customer_id: str, user: CurrentUser, db: Database):
    return service.present(await service.get_customer_or_404(db, user["workspace_id"], customer_id))


@router.put("/{customer_id}")
async def update_customer(customer_id: str, body: CustomerUpdate, user: CurrentUser, db: Database):
    return service.present(await service.update_customer(db, user["workspace_id"], customer_id, body))


@router.delete("/{customer_id}")
async def delete_customer(customer_id: str, user: CurrentUser, db: Database):
    await service.delete_customer(db, user["workspace_id"], customer_id)
    return {"deleted": True}


@router.post("/{customer_id}/enrich")
async def enrich_customer(customer_id: str, user: CurrentUser, db: Database,
                          provider=Depends(get_enrichment_provider)):
    return service.present(await service.enrich_customer(db, user["workspace_id"], customer_id, provider))
