"""Detailed-research API tests against a real MongoDB (see test_research_api.py for setup)."""
import httpx
import pytest
from bson import ObjectId

from app.main import app
from app.research import repository as repo
from app.research.agents.news_agent import NewsAgent
from app.research.llm import get_llm_client
from app.research.tools.base import ToolSet
from app.research.tools.factory import get_research_tools
from app.research.tools.simulated import SimulatedFetcher, SimulatedSearch
from app.utils.time import utcnow
from tests.conftest import RoutedLLM
from tests.test_research_api import alice, bob, customer_id, db, make_user  # noqa: F401  (fixtures)

AGENTS = ["company_intelligence", "growth_hiring", "news_developments", "technology_operations", "business_opportunity", "report_generator"]


@pytest.fixture(autouse=True)
def simulated_tools(db):  # noqa: F811
    app.dependency_overrides[get_research_tools] = lambda: ToolSet(SimulatedSearch(), SimulatedFetcher(), "simulated", "simulated",
                                                                    ["SIMULATED research mode"])


async def start(client, cid, **body):
    r = await client.post(f"/api/customers/{cid}/detailed-research", json=body)
    assert r.status_code == 202, r.text
    return r.json()


async def test_detailed_research_is_persisted_with_job_and_agent_details(db, alice):
    client, ws = alice
    cid = await customer_id(client, "Atlas")
    started = await start(client, cid)
    assert started["research_type"] == "detailed" and started["job_id"] and started["status"] in ("pending", "processing", "completed")

    st = (await client.get(f"/api/research/{started['report_id']}/status")).json()
    assert st["status"] == "completed" and st["progress"] == 100 and [a["agent"] for a in st["agents"]] == AGENTS
    job = (await client.get(f"/api/research/jobs/{started['job_id']}")).json()
    assert job["status"] == "completed" and job["progress"] == 100 and job["report_id"] == started["report_id"] and job["customer_id"] == cid

    rep = (await client.get(f"/api/research/{started['report_id']}")).json()
    assert rep["research_type"] == "detailed" and rep["report_reference_id"] == "RPT-10001" and rep["created_at"] and rep["completed_at"]
    assert [e["agent"] for e in rep["agent_executions"]] == AGENTS and all(e["duration_ms"] is not None for e in rep["agent_executions"])
    assert len(rep["final_report"]["sections"]) == 14 and rep["findings"] and rep["sources"] and rep["fit_score"]["overall"] is not None
    assert rep["subscription_recommendation"]["plan_name"] == "Enterprise" and rep["recommended_products"]
    assert rep["simulated"] is True and rep["tools"]["mode"] == "simulated" and rep["llm"]["status"] == "not_configured"
    assert rep["input_snapshot"]["customer"]["employee_count"] == 4800 and rep["parameters"] == {"use_ai": True}
    assert "Employee count" in [c["topic"] for c in rep["conflicts"]]

    stored = await db.research_reports.find_one({"_id": ObjectId(started["report_id"])})
    stored_job = await db.research_jobs.find_one({"_id": ObjectId(started["job_id"])})
    assert stored["workspace_id"] == ws == stored_job["workspace_id"] and stored_job["status"] == "completed"
    assert stored_job["started_at"] and stored_job["completed_at"]


async def test_opening_a_completed_report_never_reruns_research(db, alice):
    client, _ = alice
    cid = await customer_id(client, "Meridian")
    rid = (await start(client, cid))["report_id"]
    before = (await db.research_reports.count_documents({}), await db.research_jobs.count_documents({}))
    first = (await client.get(f"/api/research/{rid}")).json()
    for _ in range(3):
        await client.get(f"/api/research/{rid}")
        await client.get(f"/api/customers/{cid}/research-history")
        await client.get(f"/api/research/{rid}/status")
    assert (await client.get(f"/api/research/{rid}")).json() == first
    assert (await db.research_reports.count_documents({}), await db.research_jobs.count_documents({})) == before


async def test_refresh_creates_a_new_detailed_report_and_keeps_the_old_one(db, alice):
    client, _ = alice
    cid = await customer_id(client, "Meridian")
    first = (await start(client, cid))["report_id"]
    original = (await client.get(f"/api/research/{first}")).json()
    r = await client.post(f"/api/research/{first}/refresh")
    assert r.status_code == 202 and r.json()["research_type"] == "detailed"
    second = r.json()["report_id"]
    assert second != first and r.json()["job_id"]
    assert (await client.get(f"/api/research/{second}")).json()["refreshed_from"] == first
    assert (await client.get(f"/api/research/{first}")).json() == original
    hist = (await client.get(f"/api/customers/{cid}/research-history")).json()["items"]
    assert [h["id"] for h in hist] == [second, first] and all(h["research_type"] == "detailed" for h in hist)
    assert await db.research_jobs.count_documents({}) == 2


async def test_history_mixes_general_and_detailed_reports(db, alice):
    client, _ = alice
    cid = await customer_id(client, "Brightleaf")
    await client.post(f"/api/customers/{cid}/general-research", json={})
    await start(client, cid)
    hist = (await client.get(f"/api/customers/{cid}/research-history")).json()["items"]
    assert {h["research_type"] for h in hist} == {"general", "detailed"} and all(h["status"] == "completed" for h in hist)
    assert next(h for h in hist if h["research_type"] == "detailed")["simulated"] is True


async def test_detailed_research_workspace_isolation(db, alice, bob):  # noqa: F811
    a, _ = alice
    b, _ = bob
    a_cust = await customer_id(a, "Atlas")
    started = await start(a, a_cust)
    probes = [await b.post(f"/api/customers/{a_cust}/detailed-research", json={}),
              await b.get(f"/api/research/jobs/{started['job_id']}"),
              await b.get(f"/api/research/{started['report_id']}"),
              await b.get(f"/api/research/{started['report_id']}/status"),
              await b.post(f"/api/research/{started['report_id']}/refresh"),
              await b.get("/api/research/jobs/not-an-id")]
    assert [p.status_code for p in probes] == [404] * 6
    assert await db.research_reports.count_documents({}) == 1 and await db.research_jobs.count_documents({}) == 1
    # bob's job id inside bob's own workspace is a different thing entirely
    b_cust = await customer_id(b, "Atlas")
    own = await start(b, b_cust)
    assert (await a.get(f"/api/research/jobs/{own['job_id']}")).status_code == 404


async def test_preconditions_are_clear_errors(db):
    client, ws = await make_user(db, "carol@example.com", "Carol Co", seed=False)
    cid = ObjectId()
    await db.customers.insert_one({"_id": cid, "workspace_id": ws, "company_name": "X", "domain": "x.example", "customer_reference_id": "CUS-10001",
                                   "basic_information": {}, "created_at": utcnow()})
    r = await client.post(f"/api/customers/{cid}/detailed-research", json={})
    assert r.status_code == 422 and r.json()["error"]["code"] == "company_not_configured"
    assert await db.research_reports.count_documents({}) == 0 and await db.research_jobs.count_documents({}) == 0
    await client.aclose()


async def test_customer_with_only_a_website_can_be_researched_in_detail(db, alice):
    client, ws = alice
    cid = ObjectId()
    await db.customers.insert_one({"_id": cid, "workspace_id": ws, "company_name": "Bare Co", "domain": "brightleaf.example",
                                   "customer_reference_id": "CUS-19998", "basic_information": {}, "created_at": utcnow()})
    assert (await client.post(f"/api/customers/{cid}/general-research", json={})).status_code == 422  # needs profile data
    started = await start(client, str(cid))
    assert (await client.get(f"/api/research/{started['report_id']}/status")).json()["status"] == "completed"
    nothing = ObjectId()
    await db.customers.insert_one({"_id": nothing, "workspace_id": ws, "company_name": "Empty", "domain": None,
                                   "customer_reference_id": "CUS-19997", "basic_information": {}, "created_at": utcnow()})
    r = await client.post(f"/api/customers/{nothing}/detailed-research", json={})
    assert r.status_code == 422 and r.json()["error"]["code"] == "customer_not_enriched"


async def test_no_available_tools_is_reported_not_faked(db, alice):
    client, _ = alice
    app.dependency_overrides[get_research_tools] = lambda: ToolSet(None, None, "none", "none", ["nothing configured"])
    cid = await customer_id(client, "Atlas")
    r = await client.post(f"/api/customers/{cid}/detailed-research", json={})
    assert r.status_code == 422 and r.json()["error"]["code"] == "research_tools_unavailable"
    assert await db.research_reports.count_documents({}) == 0


async def test_only_one_detailed_run_at_a_time_per_customer(db, alice):
    client, ws = alice
    cid = await customer_id(client, "Atlas")
    await db.research_reports.insert_one({"_id": ObjectId(), "workspace_id": ws, "customer_id": ObjectId(cid), "research_type": "detailed",
                                          "research_status": "processing", "created_at": utcnow()})
    r = await client.post(f"/api/customers/{cid}/detailed-research", json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "research_in_progress"
    assert (await client.post(f"/api/customers/{cid}/general-research", json={})).status_code == 202  # different research type


async def test_crash_during_a_run_is_recorded_on_report_and_job(db, alice, monkeypatch):
    client, _ = alice
    async def boom(*a, **k):
        raise RuntimeError("secret internal detail")
    monkeypatch.setattr("app.research.service.run_detailed_research", boom)
    cid = await customer_id(client, "Atlas")
    started = await start(client, cid)
    st = (await client.get(f"/api/research/{started['report_id']}/status")).json()
    assert st["status"] == "failed" and "RuntimeError" in st["error"] and "secret" not in st["error"]
    job = (await client.get(f"/api/research/jobs/{started['job_id']}")).json()
    assert job["status"] == "failed" and job["error"] == st["error"]
    assert (await client.get("/api/dashboard")).json()["stats"]["pending_research"] == 0
    monkeypatch.undo()
    assert (await client.post(f"/api/customers/{cid}/detailed-research", json={})).status_code == 202  # retry works


async def test_one_agent_failing_still_completes_the_report(db, alice, monkeypatch):
    client, _ = alice
    async def boom(self, ctx, tb, store):
        raise RuntimeError("news down")
    monkeypatch.setattr(NewsAgent, "gather", boom)
    cid = await customer_id(client, "Atlas")
    rid = (await start(client, cid))["report_id"]
    rep = (await client.get(f"/api/research/{rid}")).json()
    assert rep["research_status"] == "completed"
    news = next(e for e in rep["agent_executions"] if e["agent"] == "news_developments")
    assert news["status"] == "failed" and "news down" in news["error"]
    assert rep["findings"] and rep["fit_score"]["overall"] is not None


async def test_ai_findings_are_stored_labelled_and_grounded(db, alice):
    client, _ = alice
    app.dependency_overrides[get_llm_client] = lambda: RoutedLLM()
    cid = await customer_id(client, "Atlas")
    rep = (await client.get(f"/api/research/{(await start(client, cid))['report_id']}")).json()
    assert rep["llm"]["status"] == "completed" and rep["llm"]["model"] == "fake-1"
    ai = [f for f in rep["findings"] if f["basis"] == "ai"]
    sources = {s["evidence_id"] for s in rep["sources"]}
    assert ai and all(set(f["evidence_ids"]) & sources for f in ai) and all(f["source_url"] != "https://evil.example/x" for f in ai)
    assert any(i["provenance"] == "ai_interpretation" for s in rep["final_report"]["sections"] for i in s["items"])
    no_ai = (await client.get(f"/api/research/{(await start(client, await customer_id(client, 'Meridian'), use_ai=False))['report_id']}")).json()
    assert no_ai["llm"]["status"] == "disabled" and no_ai["parameters"] == {"use_ai": False}


async def test_dashboard_counts_detailed_research_once(db, alice):
    client, ws = alice
    cid = await customer_id(client, "Atlas")
    await start(client, cid)
    d = (await client.get("/api/dashboard")).json()
    assert d["stats"]["detailed_research_completed"] == 1 and d["stats"]["pending_research"] == 0 and d["workflow"][3]["complete"]
    rid, jid = ObjectId(), ObjectId()
    await db.research_reports.insert_one({"_id": rid, "workspace_id": ws, "customer_id": ObjectId(), "research_type": "detailed", "research_status": "processing", "created_at": utcnow()})
    await db.research_jobs.insert_one({"_id": jid, "workspace_id": ws, "status": "processing", "created_at": utcnow()})
    assert (await client.get("/api/dashboard")).json()["stats"]["pending_research"] == 1  # one run = one pending item


async def test_stale_detailed_runs_fail_on_startup(db, alice):
    _, ws = alice
    rid, jid = ObjectId(), ObjectId()
    await db.research_reports.insert_one({"_id": rid, "workspace_id": ws, "customer_id": ObjectId(), "research_type": "detailed", "research_status": "processing", "created_at": utcnow()})
    await db.research_jobs.insert_one({"_id": jid, "workspace_id": ws, "status": "pending", "created_at": utcnow()})
    await repo.fail_stale_reports(db)
    assert (await db.research_reports.find_one({"_id": rid}))["research_status"] == "failed"
    j = await db.research_jobs.find_one({"_id": jid})
    assert j["status"] == "failed" and "restart" in j["error"]


async def test_new_endpoints_require_auth_and_csrf(db, alice):
    client, _ = alice
    cid = await customer_id(client, "Atlas")
    anon = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    assert (await anon.get(f"/api/research/jobs/{cid}")).status_code == 401
    assert (await anon.post(f"/api/customers/{cid}/detailed-research", json={})).status_code == 401
    no_csrf = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", cookies=client.cookies)
    assert (await no_csrf.post(f"/api/customers/{cid}/detailed-research", json={})).status_code == 403
    assert await db.research_reports.count_documents({}) == 0
    await anon.aclose(); await no_csrf.aclose()


async def test_parameters_endpoint_describes_the_tools_in_use(db, alice):
    client, _ = alice
    p = (await client.get("/api/research/parameters")).json()
    assert p["tools"]["mode"] == "simulated" and p["tools"]["web_search"] and "SIMULATED" in p["tools"]["notes"][0]
