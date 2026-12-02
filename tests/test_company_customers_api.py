"""Company configuration (manual + document upload) and customer management, against a real MongoDB."""
import io

import docx
import httpx
import pytest
from bson import ObjectId

from app.customers.enrichment import CompositeEnricher, WebsiteEnricher, WikipediaEnricher, get_enrichment_provider
from app.main import app
from app.research.llm import get_llm_client
from app.utils.time import utcnow
from tests.conftest import FakeFetcher, FakeLLM
from tests.test_research_api import alice, bob, customer_id, db, make_user  # noqa: F401  (fixtures)

DOC_TEXT = [
    "Demo Analytics builds InsightHub Analytics, a self-service analytics product for business teams in logistics.",
    "InsightHub Analytics solves manual reporting with Scheduled reports and Role-based access control for every team.",
    "Our target customers are logistics companies with 50 to 5000 employees. Their common pain point is manual reporting.",
    "Subscription plans: the Starter plan costs 199 USD per month and suits teams of up to 50 employees.",
]


def docx_bytes(paragraphs=DOC_TEXT) -> bytes:
    d = docx.Document()
    for p in paragraphs:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def pdf_bytes(paragraphs=DOC_TEXT) -> bytes:
    import fitz
    pdf = fitz.open()
    page = pdf.new_page()
    y = 72
    for p in paragraphs:
        page.insert_textbox(fitz.Rect(72, y, 540, y + 60), p, fontsize=10)
        y += 60
    data = pdf.tobytes()
    pdf.close()
    return data


EXTRACTED = ('{"company_name":"Demo Analytics","products":[{"name":"InsightHub Analytics","key_features":["Scheduled reports"]},'
             '{"name":"Ghost Suite","key_features":["Teleportation"]}],'
             '"subscription_plans":[{"name":"Starter","price":999,"billing_frequency":"monthly"},{"name":"Enterprise","price":5000}],'
             '"icp":{"target_industries":["Logistics"],"min_employees":50,"max_employees":5000}}')
MIME = {"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "pdf": "application/pdf"}


# ---------- company ----------
@pytest.mark.parametrize("kind", ["docx", "pdf"])
async def test_upload_extracts_a_draft_and_keeps_only_what_the_document_says(db, alice, kind):
    client, ws = alice
    app.dependency_overrides[get_llm_client] = lambda: FakeLLM(EXTRACTED)
    data = docx_bytes() if kind == "docx" else pdf_bytes()
    r = await client.post("/api/company/upload", files={"file": (f"profile.{kind}", data, MIME[kind])})
    assert r.status_code == 201, r.text
    out = r.json()
    assert [p["name"] for p in out["draft"]["products"]] == ["InsightHub Analytics"]  # 'Ghost Suite' is not in the document
    assert [p["name"] for p in out["draft"]["subscription_plans"]] == ["Starter"]  # 'Enterprise' is not in the document
    assert out["draft"]["subscription_plans"][0]["price"] is None  # 999 is not in the document (it says 199)
    assert any("Ghost Suite" in n for n in out["notes"]) and any("price" in n for n in out["notes"])
    assert "Subscription plans" not in out["missing"] and "Industry" in out["missing"]
    saved = await db.company_documents.find_one({"_id": ObjectId(out["document_id"])})
    assert saved["workspace_id"] == ws and saved["processing_status"] == "extracted" and saved["storage_path"].endswith(f".{kind}")
    company = (await client.get("/api/company")).json()
    assert [p["name"] for p in company["products"]] == ["InsightHub Analytics", "PipelineIQ Data Orchestration"]  # unchanged seed:
    assert company.get("config_source") == "sample_data"  # extraction alone saves nothing; the user reviews first


async def test_upload_needs_an_llm_and_rejects_bad_files(db, alice):
    client, _ = alice
    r = await client.post("/api/company/upload", files={"file": ("a.docx", docx_bytes(), MIME["docx"])})
    assert r.status_code == 503 and r.json()["error"]["code"] == "llm_not_configured"
    app.dependency_overrides[get_llm_client] = lambda: FakeLLM(EXTRACTED)
    assert (await client.post("/api/company/upload", files={"file": ("a.txt", b"hello", "text/plain")})).status_code == 415
    assert (await client.post("/api/company/upload", files={"file": ("a.docx", b"not a real docx", MIME["docx"])})).status_code == 422
    short = await client.post("/api/company/upload", files={"file": ("a.docx", docx_bytes(["Too short."]), MIME["docx"])})
    assert short.status_code == 422 and "too little" in short.json()["error"]["message"]


async def test_upload_survives_garbage_ai_output(db, alice):
    client, _ = alice
    app.dependency_overrides[get_llm_client] = lambda: FakeLLM("nope", "still nope")
    r = await client.post("/api/company/upload", files={"file": ("a.docx", docx_bytes(), MIME["docx"])})
    assert r.status_code == 422 and "could not extract" in r.json()["error"]["message"]


async def test_manual_company_profile_is_validated_saved_and_makes_research_ready(db):
    client, ws = await make_user(db, "dana@example.com", "Dana Co", seed=False)
    assert (await client.get("/api/company")).json()["ready_for_research"] is False
    bad = await client.put("/api/company", json={"subscription_plans": [{"name": "X", "billing_frequency": "hourly"}]})
    assert bad.status_code == 422
    profile = {"company_name": "", "industry": "Software", "products": [{"name": "Widget", "key_features": ["Alerts"]}],
               "subscription_plans": [{"name": "Basic", "price": 10, "min_employees": 1, "max_employees": 20}],
               "icp": {"target_industries": ["Retail"]}, "sales_strategy": {"value_proposition": "Simple."}}
    saved = (await client.put("/api/company", json=profile)).json()
    assert saved["ready_for_research"] and saved["company_name"] == "Dana Co"  # blank name keeps the registered one
    assert saved["products"][0]["name"] == "Widget" and saved["config_source"] == "user_confirmed"
    await client.aclose()


async def test_company_endpoints_enforce_workspace_and_csrf(db, alice, bob):  # noqa: F811
    a, _ = alice
    b, _ = bob
    await a.put("/api/company", json={"industry": "Aviation"})
    assert (await b.get("/api/company")).json()["industry"] != "Aviation"
    no_csrf = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", cookies=a.cookies)
    assert (await no_csrf.put("/api/company", json={})).status_code == 403
    await no_csrf.aclose()


# ---------- customers ----------
async def test_create_update_and_domain_rules(db, alice):
    client, ws = alice
    r = await client.post("/api/customers", json={"company_name": "  Acme Test  ", "domain": "https://www.Acme-Test.example/about",
                                                  "country": "India", "notes": "met at expo"})
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["company_name"] == "Acme Test" and c["domain"] == "acme-test.example" and c["customer_reference_id"].startswith("CUS-")
    assert c["basic_information"] == {"headquarters_country": "India"} and c["enrichment_status"]["status"] == "not_run"
    assert "workspace_id" not in c
    dup = await client.post("/api/customers", json={"company_name": "Other", "domain": "acme-test.example"})
    assert dup.status_code == 409
    assert (await client.post("/api/customers", json={"company_name": "Bad", "domain": "not a domain"})).status_code == 422
    assert (await client.post("/api/customers", json={"company_name": ""})).status_code == 422

    u = (await client.put(f"/api/customers/{c['id']}", json={"basic_information": {"industry": "Retail", "employee_count": 120,
                                                                                       "known_technologies": ["Shopify"]}})).json()
    assert u["basic_information"]["industry"] == "Retail" and u["basic_information"]["headquarters_country"] == "India"
    assert u["company_name"] == "Acme Test" and u["notes"] == "met at expo"  # untouched fields stay
    cleared = (await client.put(f"/api/customers/{c['id']}", json={"domain": None})).json()
    assert cleared["domain"] is None
    assert (await client.put(f"/api/customers/{c['id']}", json={"basic_information": {"employee_count": -5}})).status_code == 422
    assert (await client.put(f"/api/customers/{c['id']}", json={"workspace_id": "x"})).status_code == 422  # unknown field refused


async def test_reference_ids_do_not_collide_with_seeded_customers(db, alice):
    client, _ = alice
    refs = {c["customer_reference_id"] for c in (await client.get("/api/customers")).json()["items"]}
    new = (await client.post("/api/customers", json={"company_name": "Fresh"})).json()
    assert new["customer_reference_id"] not in refs and len(refs) == 4


async def test_delete_removes_the_customer_and_everything_attached(db, alice):
    client, ws = alice
    c = (await client.post("/api/customers", json={"company_name": "Doomed", "domain": "doomed.example"})).json()
    cid = ObjectId(c["id"])
    await db.research_reports.insert_one({"_id": ObjectId(), "workspace_id": ws, "customer_id": cid, "report_reference_id": "RPT-X1", "created_at": utcnow()})
    await db.research_jobs.insert_one({"_id": ObjectId(), "workspace_id": ws, "customer_id": cid, "created_at": utcnow()})
    await db.outreach_drafts.insert_one({"_id": ObjectId(), "workspace_id": ws, "customer_id": cid, "created_at": utcnow()})
    other = await customer_id(client, "Atlas")
    await db.research_reports.insert_one({"_id": ObjectId(), "workspace_id": ws, "customer_id": ObjectId(other), "report_reference_id": "RPT-X2", "created_at": utcnow()})
    assert (await client.delete(f"/api/customers/{c['id']}")).json() == {"deleted": True}
    assert (await client.get(f"/api/customers/{c['id']}")).status_code == 404
    for coll in (db.research_reports, db.research_jobs, db.outreach_drafts):
        assert await coll.count_documents({"customer_id": cid}) == 0
    assert await db.research_reports.count_documents({"customer_id": ObjectId(other)}) == 1  # others untouched


async def test_customer_management_is_workspace_isolated(db, alice, bob):  # noqa: F811
    a, _ = alice
    b, _ = bob
    cid = await customer_id(a, "Atlas")
    assert (await b.put(f"/api/customers/{cid}", json={"notes": "hijack"})).status_code == 404
    assert (await b.delete(f"/api/customers/{cid}")).status_code == 404
    assert (await b.post(f"/api/customers/{cid}/enrich")).status_code == 404
    assert (await a.get(f"/api/customers/{cid}")).json().get("notes") is None
    # the same domain may exist in two workspaces
    assert (await a.post("/api/customers", json={"company_name": "Shared", "domain": "shared.example"})).status_code == 201
    assert (await b.post("/api/customers", json={"company_name": "Shared", "domain": "shared.example"})).status_code == 201


# ---------- enrichment (free sources, mocked transports) ----------
def wiki_transport(title="Freshworks", extract="Freshworks is a software company."):
    def handler(request: httpx.Request):
        if request.url.path == "/w/api.php":
            return httpx.Response(200, json=[request.url.params["search"], [title], [""], [f"https://en.wikipedia.org/wiki/{title}"]])
        if request.url.path.startswith("/api/rest_v1/page/summary/"):
            return httpx.Response(200, json={"type": "standard", "extract": extract,
                                             "content_urls": {"desktop": {"page": f"https://en.wikipedia.org/wiki/{title}"}}})
        return httpx.Response(404)
    return httpx.MockTransport(handler)


SITE = '<html><head><title>Acme</title><meta name="description" content="Acme builds rockets for everyone."></head><body>x</body></html>'


def use_enricher(site_pages, transport):
    app.dependency_overrides[get_enrichment_provider] = lambda: CompositeEnricher(
        WebsiteEnricher(fetcher=FakeFetcher(site_pages)), WikipediaEnricher(transport=transport))


async def test_enrichment_prefers_the_own_website_and_records_sources(db, alice):
    client, _ = alice
    use_enricher({"acme-test.example": SITE}, wiki_transport("Acme", "Acme Wikipedia text."))
    c = (await client.post("/api/customers", json={"company_name": "Acme", "domain": "acme-test.example"})).json()
    e = (await client.post(f"/api/customers/{c['id']}/enrich")).json()
    assert e["basic_information"]["description"] == "Acme builds rockets for everyone."  # first-party wins
    st = e["enrichment_status"]
    assert st["status"] == "completed" and st["fields_enriched"] == ["description"] and st["provider"] == "website+wikipedia"
    assert {s["name"] for s in st["sources"]} == {"acme-test.example", "Wikipedia"} and st["enriched_at"]
    assert {"industry", "employee_count"} <= set(st["fields_unavailable"])  # honest about what free sources cannot give


async def test_enrichment_falls_back_to_wikipedia_and_reports_partial(db, alice):
    client, _ = alice
    use_enricher({}, wiki_transport("Freshworks", "Freshworks is a SaaS company."))  # website unreachable
    c = (await client.post("/api/customers", json={"company_name": "Freshworks Inc", "domain": "freshworks.example"})).json()
    e = (await client.post(f"/api/customers/{c['id']}/enrich")).json()
    assert e["basic_information"]["description"] == "Freshworks is a SaaS company."
    assert e["enrichment_status"]["status"] == "partial" and any("Website could not be read" in n for n in e["enrichment_status"]["notes"])


async def test_enrichment_never_overwrites_user_data_or_guesses(db, alice):
    client, _ = alice
    use_enricher({"acme-test.example": SITE}, wiki_transport("Banana Republic", "Clothing."))
    c = (await client.post("/api/customers", json={"company_name": "Acme", "domain": "acme-test.example"})).json()
    await client.put(f"/api/customers/{c['id']}", json={"basic_information": {"description": "Mine."}})
    e = (await client.post(f"/api/customers/{c['id']}/enrich")).json()
    assert e["basic_information"]["description"] == "Mine." and e["enrichment_status"]["status"] == "failed"
    # a Wikipedia article about a different company is not used
    c2 = (await client.post("/api/customers", json={"company_name": "Zebra Corp"})).json()
    e2 = (await client.post(f"/api/customers/{c2['id']}/enrich")).json()
    assert "description" not in e2["basic_information"] and any("no article clearly about" in n for n in e2["enrichment_status"]["notes"])


async def test_enrichment_failure_modes_are_reported_not_raised(db, alice):
    client, _ = alice
    def broken(request):
        return httpx.Response(503)
    use_enricher({}, httpx.MockTransport(broken))
    c = (await client.post("/api/customers", json={"company_name": "Whatever", "domain": "whatever.example"})).json()
    r = await client.post(f"/api/customers/{c['id']}/enrich")
    assert r.status_code == 200 and r.json()["enrichment_status"]["status"] == "failed"
    assert any("Wikipedia could not be used" in n for n in r.json()["enrichment_status"]["notes"])
