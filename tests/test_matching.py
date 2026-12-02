import pytest

from app.research.matching import keyword_use_case_rating
from tests.conftest import make_company, run_research, sample_profile
from app.customers.schemas import CustomerProfile


async def test_small_company_gets_lowest_tier(company):
    r = await run_research(company, sample_profile("Brightleaf"))
    sub = r["subscription_recommendation"]
    assert sub["plan_name"] == "Starter" and sub["status"] == "recommended"
    assert any("intended size" in t for t in sub["why_suitable"])
    assert sub["why_not_lower"] == "This is the lowest-priced configured plan."
    assert sub["why_not_higher"].startswith("Professional:")  # explains why a higher plan is unnecessary
    assert r["recommended_products"] == ["InsightHub Analytics"]


async def test_mid_size_company_gets_middle_tier(company):
    r = await run_research(company, sample_profile("Meridian"))
    sub = r["subscription_recommendation"]
    assert sub["plan_name"] == "Professional"
    assert "Starter" in sub["why_not_lower"] and "intended range" in sub["why_not_lower"]
    assert sub["requirements_satisfied"]  # Salesforce / Snowflake connectors


async def test_large_complex_company_gets_enterprise_because_plans_justify_it(company):
    r = await run_research(company, sample_profile("Atlas"))
    sub = r["subscription_recommendation"]
    assert sub["plan_name"] == "Enterprise"
    pro = next(e for e in sub["plan_evaluations"] if e["plan_name"] == "Professional")
    assert any("Kafka" in v for v in pro["hard_violations"])  # evidence-based gap on the lower plan
    assert sub["provisional"] and any("inferred" in t for t in sub["provisional_reasons"])
    assert "highest-priced" in sub["why_not_higher"]


async def test_enterprise_is_not_chosen_when_cheaper_plan_fully_fits():
    # A big customer with no evidence-based needs, and a Professional plan configured for its size.
    company = make_company()
    company.subscription_plans[1].max_employees = 10000
    company.subscription_plans[1].included_features += ["SSO and SAML", "Audit logs"]
    big = CustomerProfile(company_name="Big Quiet Co", industry="Software", employee_count=3000)
    r = await run_research(company, big)
    assert r["subscription_recommendation"]["plan_name"] == "Professional"


async def test_hard_employee_cap_pushes_to_next_plan():
    company = make_company()
    company.subscription_plans[0].usage_limits["max_employees"] = 20
    mid = CustomerProfile(company_name="Thirty", industry="Software", employee_count=30,
                          known_technologies=["Google Sheets"])
    r = await run_research(company, mid)
    sub = r["subscription_recommendation"]
    starter = next(e for e in sub["plan_evaluations"] if e["plan_name"] == "Starter")
    assert any("limit is 20" in v for v in starter["hard_violations"])
    assert sub["plan_name"] != "Starter"


async def test_missing_employee_count_is_provisional_and_recommends_nothing(company):
    r = await run_research(company, sample_profile("Quillbright"))
    sub = r["subscription_recommendation"]
    assert sub["status"] == "insufficient_data" and sub["plan_name"] is None and sub["provisional"]
    assert r["fit_score"]["provisional"] and r["fit_score"]["confidence"] == "low"


async def test_product_results_have_required_fields(company):
    r = await run_research(company, sample_profile("Atlas"))
    for m in r["product_matches"]:
        for key in ("product_name", "relevance_score", "matching_features", "potential_use_cases",
                    "unmet_requirements", "explanation"):
            assert key in m
        assert m["explanation"]
    top = r["product_matches"][0]
    assert top["product_name"].startswith("PipelineIQ")
    assert {"Snowflake", "Kafka", "BigQuery"} <= {f["feature"] for f in top["matching_features"]}


async def test_requirements_are_not_invented(company):
    quill = await run_research(company, sample_profile("Quillbright"))
    assert all(not m["matching_features"] and not m["unmet_requirements"] for m in quill["product_matches"])
    bright = await run_research(company, sample_profile("Brightleaf"))
    reqs = {u["requirement"] for m in bright["product_matches"] for u in m["unmet_requirements"]}
    assert reqs <= {"Integration with Google Sheets", "Integration with PostgreSQL"}  # only what the data states


def test_keyword_rating_unknown_without_text(company):
    rating = keyword_use_case_rating(company.products[0], CustomerProfile(company_name="X", employee_count=5))
    assert rating.rating == "unknown"


async def test_subscription_analysis_can_be_disabled(company):
    from app.research.schemas import ResearchParameters
    r = await run_research(company, sample_profile("Meridian"), ResearchParameters(subscription_analysis=False))
    assert r["subscription_recommendation"] is None
