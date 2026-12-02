"""Integration tests against a real MongoDB (default mongodb://localhost:27017, override with
TEST_MONGODB_URI). Each test gets its own throwaway database. Skipped if MongoDB is unreachable."""
import os
import uuid

import httpx
import pytest
from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from app import database
from app.config import get_settings
from app.main import app
from app.research import repository as repo
from app.research.llm import get_llm_client
from app.utils.sample_data import SAMPLE_CUSTOMERS, seed_workspace
from app.utils.time import utcnow
from tests.conftest import FakeLLM
from tests.test_report import assessments, narrative


@pytest.fixture
async def db(monkeypatch):
    name = f"si_test_{uuid.uuid4().hex[:8]}"
    monkeypatch.setenv("MONGODB_URI", os.environ.get("TEST_MONGODB_URI", "mongodb://localhost:27017"))
    monkeypatch.setenv("MONGODB_DB_NAME", name)
    get_settings.cache_clear()
    try:
        await database.connect_to_mongo()
    except Exception:
        get_settings.cache_clear()
        pytest.skip("MongoDB is not reachable")
    app.dependency_overrides[get_llm_client] = lambda: None
    yield database.get_db()
    app.dependency_overrides.clear()
    await database._mongo.client.drop_database(name)
    await database.close_mongo()
    get_settings.cache_clear()


async def make_user(db, email: str, company: str, seed: bool = True):
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    r = await client.post("/api/auth/register", json={"name": email.split("@")[0].title(), "email": email,
                                                       "password": "correct-horse-battery", "company_name": company})
    assert r.status_code == 201, r.text
    client.headers["X-CSRF-Token"] = client.cookies.get("csrf_token")
    ws = ObjectId(r.json()["workspace_id"])
    if seed:
        await seed_workspace(db, ws)
    return client, ws


async def customer_id(client, prefix: str) -> str:
    items = (await client.get("/api/customers")).json()["items"]
    return next(c["id"] for c in items if c["company_name"].startswith(prefix))


@pytest.fixture
async def alice(db):
    client, ws = await make_user(db, "alice@example.com", "Alice Co")
    yield client, ws
    await client.aclose()


@pytest.fixture
async def bob(db):
    client, ws = await make_user(db, "bob@example.com", "Bob Co")
    yield client, ws
    await client.aclose()


async def test_general_research_is_persisted_with_full_record(db, alice):
    client, ws = alice
    cid = await customer_id(client, "Meridian")
    r = await client.post(f"/api/customers/{cid}/general-research", json={})
    assert r.status_code == 202
    report_id = r.json()["report_id"]

    assert (await client.get(f"/api/research/{report_id}/status")).json()["status"] == "completed"
    rep = (await client.get(f"/api/research/{report_id}")).json()
    assert rep["report_reference_id"] == "RPT-10001" and rep["research_type"] == "general"
    assert rep["research_status"] == "completed" and rep["customer_id"] == cid
    assert rep["parameters"]["industry_match"] is True
    assert rep["input_snapshot"]["customer"]["employee_count"] == 240
    assert rep["input_snapshot"]["company"]["subscription_plans"]
    assert rep["subscription_recommendation"]["plan_name"] == "Professional"
    assert rep["fit_score"]["overall"] is not None and rep["fit_score"]["dimensions"]
    assert len(rep["final_report"]["sections"]) == 13
    assert rep["created_at"] and rep["completed_at"] and "workspace_id" not in rep

    stored = await db.research_reports.find_one({"_id": ObjectId(report_id)})  # really in MongoDB
    assert stored["workspace_id"] == ws and stored["customer_id"] == ObjectId(cid)
    assert stored["scoring_weights"]["industry_match"] == 0.2


async def test_refresh_creates_new_report_and_preserves_history(db, alice):
    client, _ = alice
    cid = await customer_id(client, "Brightleaf")
    first = (await client.post(f"/api/customers/{cid}/general-research", json={})).json()["report_id"]
    original = (await client.get(f"/api/research/{first}")).json()

    r = await client.post(f"/api/research/{first}/refresh")
    assert r.status_code == 202
    second = r.json()["report_id"]
    assert second != first

    history = (await client.get(f"/api/customers/{cid}/research-history")).json()["items"]
    assert [h["id"] for h in history] == [second, first]  # newest first, both kept
    assert history[0]["refreshed_from"] == first and history[0]["status"] == "completed"
    assert history[0]["report_reference_id"] == "RPT-10002"
    assert (await client.get(f"/api/research/{first}")).json() == original  # old report untouched


async def test_workspace_isolation(db, alice, bob):
    a, _ = alice
    b, _ = bob
    a_cust = await customer_id(a, "Meridian")
    a_report = (await a.post(f"/api/customers/{a_cust}/general-research", json={})).json()["report_id"]

    assert a_cust not in {c["id"] for c in (await b.get("/api/customers")).json()["items"]}
    probes = [
        await b.get(f"/api/customers/{a_cust}"),
        await b.post(f"/api/customers/{a_cust}/general-research", json={}),
        await b.get(f"/api/customers/{a_cust}/research-history"),
        await b.get(f"/api/research/{a_report}"),
        await b.get(f"/api/research/{a_report}/status"),
        await b.post(f"/api/research/{a_report}/refresh"),
    ]
    assert [p.status_code for p in probes] == [404] * 6
    assert (await b.get("/api/research/not-an-id")).status_code == 404  # same answer as "not yours"
    assert await db.research_reports.count_documents({}) == 1  # bob's attempts created nothing

    own = await customer_id(b, "Meridian")  # bob has his own sample customers
    assert (await b.post(f"/api/customers/{own}/general-research", json={})).status_code == 202
    assert len((await a.get(f"/api/customers/{a_cust}/research-history")).json()["items"]) == 1


async def test_reference_ids_are_per_workspace(db, alice, bob):
    ids = []
    for client in (alice[0], bob[0]):
        cid = await customer_id(client, "Atlas")
        rid = (await client.post(f"/api/customers/{cid}/general-research", json={})).json()["report_id"]
        ids.append((await client.get(f"/api/research/{rid}")).json()["report_reference_id"])
    assert ids == ["RPT-10001", "RPT-10001"]
    with pytest.raises(DuplicateKeyError):  # unique within a workspace
        doc = await db.research_reports.find_one({})
        await db.research_reports.insert_one({**doc, "_id": ObjectId()})


async def test_unconfigured_company_gets_clear_error(db):
    client, ws = await make_user(db, "carol@example.com", "Carol Co", seed=False)
    cid = ObjectId()
    await db.customers.insert_one({"_id": cid, "workspace_id": ws, "company_name": "X", "customer_reference_id": "CUS-10001",
                                   "basic_information": {"industry": "Software"}, "created_at": utcnow()})
    r = await client.post(f"/api/customers/{cid}/general-research", json={})
    err = r.json()["error"]
    assert r.status_code == 422 and err["code"] == "company_not_configured"
    assert "company configuration" in err["message"] and err["gaps"]
    assert await db.research_reports.count_documents({}) == 0
    await client.aclose()


async def test_customer_without_information_is_rejected(db, alice):
    client, ws = alice
    cid = ObjectId()
    await db.customers.insert_one({"_id": cid, "workspace_id": ws, "company_name": "Empty Co", "customer_reference_id": "CUS-19999",
                                   "basic_information": {}, "created_at": utcnow()})
    r = await client.post(f"/api/customers/{cid}/general-research", json={})
    assert r.status_code == 422 and r.json()["error"]["code"] == "customer_not_enriched"


async def test_second_run_while_active_is_rejected(db, alice):
    client, ws = alice
    cid = await customer_id(client, "Meridian")
    await db.research_reports.insert_one({"_id": ObjectId(), "workspace_id": ws, "customer_id": ObjectId(cid),
                                          "research_type": "general", "research_status": "processing", "created_at": utcnow()})
    r = await client.post(f"/api/customers/{cid}/general-research", json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "research_in_progress"


async def test_failed_generation_is_recorded_not_lost(db, alice, monkeypatch):
    client, _ = alice
    async def boom(*a, **k):
        raise RuntimeError("kaboom")
    monkeypatch.setattr("app.research.service.generate_general_research", boom)
    cid = await customer_id(client, "Meridian")
    rid = (await client.post(f"/api/customers/{cid}/general-research", json={})).json()["report_id"]
    st = (await client.get(f"/api/research/{rid}/status")).json()
    assert st["status"] == "failed" and "RuntimeError" in st["error"] and "kaboom" not in st["error"]
    assert (await client.get("/api/dashboard")).json()["stats"]["pending_research"] == 0
    hist = (await client.get(f"/api/customers/{cid}/research-history")).json()["items"]
    assert hist[0]["status"] == "failed"
    monkeypatch.undo()
    assert (await client.post(f"/api/customers/{cid}/general-research", json={})).status_code == 202  # can retry


async def test_stale_in_progress_reports_are_failed_on_startup(db, alice):
    _, ws = alice
    rid = ObjectId()
    await db.research_reports.insert_one({"_id": rid, "workspace_id": ws, "customer_id": ObjectId(), "research_type": "general",
                                          "research_status": "processing", "created_at": utcnow()})
    assert await repo.fail_stale_reports(db) == 1
    doc = await db.research_reports.find_one({"_id": rid})
    assert doc["research_status"] == "failed" and "restart" in doc["error"]


async def test_ai_results_are_persisted_when_llm_configured(db, alice):
    client, _ = alice
    app.dependency_overrides[get_llm_client] = lambda: FakeLLM(assessments(), narrative())
    cid = await customer_id(client, "Meridian")
    rid = (await client.post(f"/api/customers/{cid}/general-research", json={})).json()["report_id"]
    rep = (await client.get(f"/api/research/{rid}")).json()
    assert rep["llm"]["status"] == "completed" and rep["llm"]["model"] == "fake-1"
    assert any(i["provenance"] == "ai_interpretation" for s in rep["final_report"]["sections"] for i in s["items"])


async def test_parameters_can_be_customised_and_are_stored(db, alice):
    client, _ = alice
    cid = await customer_id(client, "Meridian")
    r = await client.post(f"/api/customers/{cid}/general-research",
                          json={"parameters": {"geographic_match": False, "subscription_analysis": False}})
    rep = (await client.get(f"/api/research/{r.json()['report_id']}")).json()
    assert rep["parameters"]["geographic_match"] is False and rep["subscription_recommendation"] is None
    bad = await client.post(f"/api/customers/{cid}/general-research", json={"parameters": {
        k: False for k in ("industry_match", "company_size_match", "geographic_match", "icp_fit",
                           "product_feature_compatibility", "use_case_relevance")}})
    assert bad.status_code == 422


async def test_auth_and_csrf_are_enforced(db, alice):
    client, _ = alice
    cid = await customer_id(client, "Meridian")
    anon = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    for path in (f"/api/customers/{cid}/research-history", f"/api/research/{cid}", "/api/research/parameters", "/api/company"):
        assert (await anon.get(path)).status_code == 401
    no_csrf = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", cookies=client.cookies)
    r = await no_csrf.post(f"/api/customers/{cid}/general-research", json={})
    assert r.status_code == 403
    await anon.aclose(); await no_csrf.aclose()


async def test_dashboard_reflects_research(db, alice):
    client, _ = alice
    cid = await customer_id(client, "Atlas")
    await client.post(f"/api/customers/{cid}/general-research", json={})
    d = (await client.get("/api/dashboard")).json()
    assert d["stats"]["total_customers"] == len(SAMPLE_CUSTOMERS)
    assert d["stats"]["basic_research_completed"] == 1 and d["stats"]["pending_research"] == 0
    assert d["recent"]["reports"][0]["customer_name"].startswith("Atlas") and d["recent"]["reports"][0]["customer_id"] == cid
    assert d["workflow"][1]["complete"] and d["workflow"][2]["complete"] and not d["workflow"][3]["complete"]


async def test_research_parameters_endpoint(db, alice):
    client, _ = alice
    p = (await client.get("/api/research/parameters")).json()
    assert p["ai_available"] is False and p["defaults"]["industry_match"] is True
    assert sum(p["weights"].values()) == pytest.approx(1.0)
