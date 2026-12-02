"""Explainable fit score, computed entirely by backend rules.

overall = sum(effective_weight_i * score_i) over dimensions that are enabled AND have
enough data. Weights of the remaining dimensions are re-normalised to sum to 1, and the
share of enabled weight that could be evaluated ("coverage") drives the confidence label.
The LLM never produces a number that goes into this score directly.
"""
from app.company.schemas import CompanyProfile
from app.customers.schemas import CustomerProfile
from app.research.geo import is_global, place_terms
from app.research.schemas import DimensionResult, FitScore, ProductMatch, ResearchParameters
from app.research.scoring_config import (
    BAND_MODERATE, BAND_STRONG, CONFIDENCE_HIGH, CONFIDENCE_MEDIUM, FIT_DIMENSIONS, RATING_SCORES,
)
from app.research.text import norm, tokens

Raw = tuple[float | None, str, dict]  # (score 0-100 or None, explanation, inputs)


def score_industry(company: CompanyProfile, customer: CustomerProfile) -> Raw:
    targets = [t for t in company.icp.target_industries if t.strip()]
    if not targets:
        return None, "Your ICP does not list target industries.", {}
    if not customer.industry:
        return None, "Customer industry is not available.", {}
    c = norm(customer.industry)
    inputs = {"customer_industry": customer.industry, "target_industries": targets}
    for t in targets:
        if norm(t) == c:
            return 100.0, f"'{customer.industry}' is one of your target industries.", inputs
    ctok = tokens(customer.industry, drop_generic=False)
    for t in targets:
        tn, ttok = norm(t), tokens(t, drop_generic=False)
        if tn in c or c in tn or (ttok and ctok and len(ttok & ctok) / len(ttok | ctok) >= 0.5):
            return 70.0, f"'{customer.industry}' is related to your target industry '{t}'.", inputs
    return 0.0, f"'{customer.industry}' is not among your target industries ({', '.join(targets)}).", inputs


def score_size(company: CompanyProfile, customer: CustomerProfile) -> Raw:
    lo, hi = company.icp.min_employees, company.icp.max_employees
    if lo is None and hi is None:
        return None, "Your ICP does not define a target employee range.", {}
    n = customer.employee_count
    if n is None:
        return None, "Customer employee count is not available.", {}
    inputs = {"employee_count": n, "icp_min": lo, "icp_max": hi}
    rng = f"{lo if lo is not None else 0:,}-{f'{hi:,}' if hi is not None else 'no upper limit'}"
    if (lo is None or n >= lo) and (hi is None or n <= hi):
        return 100.0, f"{n:,} employees is inside your ICP range ({rng}).", inputs
    if lo is not None and n < lo:
        score = round(100.0 * n / lo, 1)
        return score, f"{n:,} employees is below your ICP range ({rng}); score scales with n/min = {score:.0f}.", inputs
    score = round(100.0 * hi / n, 1)
    return score, f"{n:,} employees is above your ICP range ({rng}); score scales with max/n = {score:.0f}.", inputs


def score_geography(company: CompanyProfile, customer: CustomerProfile) -> Raw:
    targets = [t for t in company.icp.target_regions if t.strip()]
    if not targets:
        return None, "Your ICP does not list target regions.", {}
    hq_terms: set[str] = set()
    for place in (customer.headquarters, customer.headquarters_country):
        if place:
            hq_terms |= place_terms(place)
    presence_terms: set[str] = set()
    for place in customer.geographic_presence:
        presence_terms |= place_terms(place)
    if not hq_terms and not presence_terms:
        return None, "Customer headquarters and geographic presence are not available.", {}
    inputs = {"target_regions": targets, "headquarters": customer.headquarters or customer.headquarters_country,
              "presence": customer.geographic_presence}
    if is_global(targets):
        return 100.0, "Your ICP targets all regions.", inputs
    target_terms = {t for x in targets for t in place_terms(x)}
    if hq_terms & target_terms:
        return 100.0, "Customer headquarters is in a target region.", inputs
    if presence_terms & target_terms:
        return 70.0, "Customer is present in a target region, but is not headquartered there.", inputs
    return 0.0, f"No overlap between the customer's locations and your target regions ({', '.join(targets)}).", inputs


def score_icp_fit(company: CompanyProfile, customer: CustomerProfile) -> Raw:
    parts, lines = [], []
    icp = company.icp
    if icp.target_business_models and customer.business_model:
        ok = any(norm(m) == norm(customer.business_model) or norm(m) in norm(customer.business_model)
                 for m in icp.target_business_models)
        parts.append(100.0 if ok else 0.0)
        lines.append(f"business model '{customer.business_model}' {'matches' if ok else 'is not in'} your target models")
    if icp.target_business_maturity and customer.business_maturity:
        ok = any(norm(m) == norm(customer.business_maturity) for m in icp.target_business_maturity)
        parts.append(100.0 if ok else 0.0)
        lines.append(f"maturity '{customer.business_maturity}' {'matches' if ok else 'is not in'} your target maturity stages")
    if not parts:
        return None, "Business model/maturity cannot be compared (missing on the customer or in your ICP).", {}
    return round(sum(parts) / len(parts), 1), "; ".join(lines).capitalize() + ".", {}


def _feature_dimension(matches: list[ProductMatch]) -> Raw:
    scored = [(m.components.get("requirements"), m) for m in matches if m.components.get("requirements") is not None]
    if not scored:
        return None, "No customer requirements could be derived from the profile, so feature fit was not assessed.", {}
    score, best = max(scored, key=lambda t: t[0])
    return score, f"Best feature coverage is {best.product_name}: {score:.0f}% of derived requirements are supported.", {"product": best.product_name}


def _use_case_dimension(matches: list[ProductMatch]) -> Raw:
    scored = [(RATING_SCORES[m.use_case_rating], m) for m in matches if m.use_case_rating in RATING_SCORES]
    if not scored:
        return None, "Not enough descriptive customer information to judge use-case relevance.", {}
    score, best = max(scored, key=lambda t: t[0])
    return score, f"Best use-case relevance is {best.product_name}: {best.use_case_rating} ({best.rating_method}).", {"product": best.product_name}


def compute_fit_score(company: CompanyProfile, customer: CustomerProfile, params: ResearchParameters,
                      weights: dict[str, float], matches: list[ProductMatch]) -> FitScore:
    raw: dict[str, Raw] = {
        "industry_match": score_industry(company, customer),
        "company_size_match": score_size(company, customer),
        "geographic_match": score_geography(company, customer),
        "icp_fit": score_icp_fit(company, customer),
        "product_feature_compatibility": _feature_dimension(matches),
        "use_case_relevance": _use_case_dimension(matches),
    }
    enabled = set(params.enabled_dimensions())
    evaluated = {k for k in enabled if raw[k][0] is not None and weights.get(k, 0) > 0}
    total_enabled = sum(weights.get(k, 0) for k in enabled)
    total_eval = sum(weights[k] for k in evaluated)

    dims: list[DimensionResult] = []
    for key, label in FIT_DIMENSIONS.items():
        score, explanation, inputs = raw[key]
        if key not in enabled:
            dims.append(DimensionResult(key=key, label=label, weight=weights.get(key, 0), status="disabled",
                                        explanation="Disabled in the research parameters."))
        elif key in evaluated:
            dims.append(DimensionResult(key=key, label=label, weight=weights[key], score=score,
                                        effective_weight=round(weights[key] / total_eval, 4),
                                        status="evaluated", explanation=explanation, inputs=inputs))
        else:
            reason = explanation if score is None else "Weight is zero."
            dims.append(DimensionResult(key=key, label=label, weight=weights.get(key, 0),
                                        status="insufficient_data", explanation=reason, inputs=inputs))

    overall = None
    if evaluated:
        overall = round(sum(d.score * d.effective_weight for d in dims if d.status == "evaluated"), 1)
    coverage = round(total_eval / total_enabled, 3) if total_enabled > 0 else 0.0
    confidence = "high" if coverage >= CONFIDENCE_HIGH else "medium" if coverage >= CONFIDENCE_MEDIUM else "low"
    band = ("unscored" if overall is None else
            "strong" if overall >= BAND_STRONG else "moderate" if overall >= BAND_MODERATE else "weak")

    formula = " + ".join(f"{d.label} {d.score:.0f} x {d.effective_weight:.2f}" for d in dims if d.status == "evaluated")
    skipped = [d.label for d in dims if d.status == "insufficient_data"]
    explanation = (
        "No criterion had enough data to be scored." if overall is None else
        f"Overall {overall:.1f}/100 is the weighted average of {len(evaluated)} evaluated criteria."
        + (f" {len(skipped)} criteri{'on' if len(skipped) == 1 else 'a'} lacked data and "
           f"{'was' if len(skipped) == 1 else 'were'} excluded (weights re-normalised): {', '.join(skipped)}." if skipped else "")
        + f" Confidence is {confidence} ({coverage:.0%} of the enabled weighting could be evaluated)."
    )
    return FitScore(
        overall=overall, band=band, confidence=confidence, coverage=coverage,
        provisional=confidence != "high", dimensions=dims,
        missing_information=collect_missing_information(company, customer, params, dims),
        explanation=explanation, formula=formula,
    )


_CUSTOMER_FIELDS = [
    ("industry", "industry"), ("employee_count", "employee count"), ("business_model", "business model"),
    ("business_maturity", "business maturity"), ("description", "company description"),
    ("known_technologies", "known technologies"),
]


def collect_missing_information(company: CompanyProfile, customer: CustomerProfile,
                                params: ResearchParameters, dims: list[DimensionResult]) -> list[str]:
    out: list[str] = []
    for attr, label in _CUSTOMER_FIELDS:
        if getattr(customer, attr) in (None, "", []):
            out.append(f"Customer {label} is not available from enrichment.")
    if not customer.headquarters and not customer.headquarters_country and not customer.geographic_presence:
        out.append("Customer headquarters / geographic presence is not available from enrichment.")
    icp = company.icp
    if params.industry_match and not icp.target_industries:
        out.append("Your ICP has no target industries.")
    if params.company_size_match and icp.min_employees is None and icp.max_employees is None:
        out.append("Your ICP has no target employee range.")
    if params.geographic_match and not icp.target_regions:
        out.append("Your ICP has no target regions.")
    if params.icp_fit and not icp.target_business_models and not icp.target_business_maturity:
        out.append("Your ICP has no target business models or maturity stages.")
    for p in company.subscription_plans:
        if p.min_employees is None and p.max_employees is None and "max_employees" not in p.usage_limits:
            out.append(f"Plan '{p.name}' has no intended employee range, so its size fit cannot be checked.")
    for p in company.products:
        if not p.key_features:
            out.append(f"Product '{p.name}' lists no key features.")
    out.append("No customer usage data (users, data volume) is available; usage limits other than employee count cannot be verified.")
    return list(dict.fromkeys(out))
