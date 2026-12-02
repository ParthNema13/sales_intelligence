"""General-research pipeline: pure orchestration, no database access.

requirements -> (optional AI use-case rating) -> product matching -> subscription ->
fit score -> (optional AI narrative) -> report
"""
from collections.abc import Awaitable, Callable

from app.company.schemas import CompanyProfile
from app.customers.schemas import CustomerProfile
from app.research.interpreter import AIError, AIInterpreter
from app.research.llm import LLMClient
from app.research.matching import UseCaseRating, keyword_use_case_rating, match_products, recommended_products
from app.research.report import build_report
from app.research.requirements import derive_requirement_signals
from app.research.schemas import ResearchParameters
from app.research.scoring import compute_fit_score, score_industry
from app.research.subscription import recommend_subscription

StageCallback = Callable[[str], Awaitable[None]]


async def _noop(_: str) -> None:
    return None


async def generate_general_research(
    company: CompanyProfile, customer: CustomerProfile, params: ResearchParameters, meta: dict,
    *, llm: LLMClient | None, weights: dict[str, float], on_stage: StageCallback = _noop,
) -> dict:
    llm_info: dict = {"status": "disabled", "provider": None, "model": None, "messages": []}
    interpreter: AIInterpreter | None = None
    if params.use_ai:
        if llm is None:
            llm_info.update(status="not_configured", messages=[
                "AI interpretation was skipped because no LLM is configured (set LLM_PROVIDER, LLM_API_KEY and "
                "LLM_MODEL in .env). Use-case relevance used keyword matching, and narrative parts are rule-based only."])
        else:
            interpreter = AIInterpreter(llm)
            llm_info.update(status="completed", provider=llm.provider, model=llm.model)

    await on_stage("deriving_requirements")
    signals = derive_requirement_signals(customer)

    ratings: dict[str, UseCaseRating] = {p.name: keyword_use_case_rating(p, customer) for p in company.products}
    if not params.use_case_relevance:
        ratings = {n: UseCaseRating("unknown", "disabled", "Use-case relevance was disabled.") for n in ratings}
    elif interpreter:
        await on_stage("ai_use_case_assessment")
        try:
            ratings.update(await interpreter.assess_use_cases(company, customer))
        except AIError as exc:
            llm_info["status"] = "partial"
            llm_info["messages"].append(f"AI use-case assessment failed ({exc}); keyword matching was used instead.")

    await on_stage("matching_products")
    industry_score = score_industry(company, customer)[0]
    matches = match_products(company, signals, ratings, industry_score, params)
    recommended = recommended_products(matches)

    await on_stage("recommending_subscription")
    subscription = (recommend_subscription(company, customer, signals, [m.product_name for m in recommended])
                    if params.subscription_analysis else None)

    await on_stage("scoring")
    fit = compute_fit_score(company, customer, params, weights, matches)

    narrative = None
    requested = ["executive_summary"] + [k for k in ("opportunities", "pain_points", "sales_approach") if getattr(params, k)]
    if interpreter:
        await on_stage("ai_narrative")
        calculated = {
            "fit_score": {"overall": fit.overall, "band": fit.band, "confidence": fit.confidence,
                          "dimensions": {d.key: d.score for d in fit.dimensions if d.status == "evaluated"}},
            "recommended_products": [{"name": m.product_name, "relevance": m.relevance_score,
                                      "matching_features": [f.feature for f in m.matching_features]} for m in recommended],
            "recommended_plan": (subscription.plan_name if subscription else None),
            "plan_is_provisional": (subscription.provisional if subscription else None),
            "requirement_signals": [{"label": s.label, "basis": s.basis} for s in signals],
            "missing_information": fit.missing_information,
        }
        try:
            narrative = await interpreter.write_narrative(company, customer, calculated, requested)
        except AIError as exc:
            llm_info["status"] = "failed" if llm_info["status"] == "partial" else "partial"
            llm_info["messages"].append(f"AI narrative failed ({exc}); the rule-based report is shown without it.")

    await on_stage("writing_report")
    report = build_report(company=company, customer=customer, meta=meta, params=params, matches=matches,
                          recommended=recommended, subscription=subscription, fit=fit, narrative=narrative)
    return {
        "product_matches": [m.model_dump(mode="json") for m in matches],
        "recommended_products": [m.product_name for m in recommended],
        "subscription_recommendation": subscription.model_dump(mode="json") if subscription else None,
        "fit_score": fit.model_dump(mode="json"),
        "final_report": report.model_dump(mode="json"),
        "llm": llm_info,
    }
