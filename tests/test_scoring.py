import pytest
from pydantic import ValidationError

from app.research.schemas import ResearchParameters
from app.research.scoring import score_size
from app.research.scoring_config import DEFAULT_FIT_WEIGHTS, load_fit_weights
from app.customers.schemas import CustomerProfile
from tests.conftest import run_research, sample_profile


def test_default_weights_sum_to_one():
    assert sum(DEFAULT_FIT_WEIGHTS.values()) == pytest.approx(1.0)


async def test_overall_is_weighted_average_of_evaluated_dimensions(company):
    r = await run_research(company, sample_profile("Meridian"))
    fit = r["fit_score"]
    evaluated = [d for d in fit["dimensions"] if d["status"] == "evaluated"]
    assert sum(d["effective_weight"] for d in evaluated) == pytest.approx(1.0, abs=1e-3)
    recomputed = sum(d["score"] * d["effective_weight"] for d in evaluated)
    assert fit["overall"] == pytest.approx(recomputed, abs=0.11)
    assert fit["formula"] and fit["explanation"]
    assert fit["band"] == "strong" and fit["confidence"] == "high"


async def test_missing_data_lowers_confidence_and_renormalises(company):
    r = await run_research(company, sample_profile("Quillbright"))
    fit = r["fit_score"]
    assert fit["coverage"] < 0.6 and fit["confidence"] == "low"
    skipped = [d for d in fit["dimensions"] if d["status"] == "insufficient_data"]
    assert {d["key"] for d in skipped} >= {"company_size_match", "geographic_match"}
    assert any("employee count" in m for m in fit["missing_information"])


async def test_disabled_dimension_is_excluded(company):
    r = await run_research(company, sample_profile("Meridian"), ResearchParameters(company_size_match=False))
    dims = {d["key"]: d for d in r["fit_score"]["dimensions"]}
    assert dims["company_size_match"]["status"] == "disabled" and dims["company_size_match"]["score"] is None
    assert sum(d["effective_weight"] or 0 for d in dims.values()) == pytest.approx(1.0, abs=1e-3)


def test_at_least_one_dimension_required():
    off = {k: False for k in ResearchParameters().enabled_dimensions()}
    with pytest.raises(ValidationError):
        ResearchParameters(**off)


def test_size_score_scales_outside_icp(company):
    below = score_size(company, CustomerProfile(company_name="a", employee_count=5))[0]  # ICP min is 10
    above = score_size(company, CustomerProfile(company_name="b", employee_count=20000))[0]  # ICP max 10000
    assert below == pytest.approx(50.0) and above == pytest.approx(50.0)
    assert score_size(company, CustomerProfile(company_name="c", employee_count=500))[0] == 100.0


async def test_weights_are_configurable(company, monkeypatch):
    from app.config import get_settings
    monkeypatch.setenv("FIT_SCORE_WEIGHTS", '{"industry_match": 1.0, "company_size_match": 0.0}')
    get_settings.cache_clear()
    try:
        w = load_fit_weights()
        assert w["industry_match"] == 1.0 and w["company_size_match"] == 0.0 and w["icp_fit"] == 0.10
        r = await run_research(company, sample_profile("Meridian"), weights=w)
        size = next(d for d in r["fit_score"]["dimensions"] if d["key"] == "company_size_match")
        assert size["status"] == "insufficient_data"  # zero weight => not part of the score
        monkeypatch.setenv("FIT_SCORE_WEIGHTS", '{"bogus": 1}')
        get_settings.cache_clear()
        with pytest.raises(ValueError):
            load_fit_weights()
    finally:
        monkeypatch.delenv("FIT_SCORE_WEIGHTS", raising=False)
        get_settings.cache_clear()


async def test_outside_icp_scores_low(company):
    odd = CustomerProfile(company_name="Odd", industry="Mining", employee_count=40000, headquarters_country="Chile",
                          business_model="Cooperative", business_maturity="established")
    r = await run_research(company, odd)
    assert r["fit_score"]["overall"] < 50 and r["fit_score"]["band"] == "weak"
