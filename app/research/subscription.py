"""Subscription recommendation: the *best-fitting* plan, never simply the biggest.

Selection order (lexicographic, lower is better):
  1. hard violations  - employee cap exceeded, evidence-based requirement the plan lacks,
                        plan excludes the top recommended product
  2. size mismatch    - customer outside the plan's intended employee range
  3. soft gaps        - inferred requirements the plan lacks, other recommended products
                        not included
  4. annual price     - cheapest wins ties
"""
from app.company.schemas import CompanyProfile, SubscriptionPlan
from app.customers.schemas import CustomerProfile
from app.research.requirements import satisfied_by
from app.research.schemas import PlanEvaluation, RequirementSignal, SubscriptionRecommendation

_ANNUAL = {"monthly": 12, "quarterly": 4, "annual": 1, "one_time": 1}
_PER = {"monthly": "month", "quarterly": "quarter", "annual": "year", "one_time": "one-time"}


def annual_price(plan: SubscriptionPlan) -> float | None:
    return None if plan.price is None else plan.price * _ANNUAL[plan.billing_frequency]


def price_display(plan: SubscriptionPlan) -> str | None:
    if plan.price is None:
        return None
    per = "" if plan.billing_frequency == "one_time" else f"/{_PER[plan.billing_frequency]}"
    return f"{plan.currency} {plan.price:,.0f}{per}"


def _range_text(plan: SubscriptionPlan) -> str:
    lo, hi = plan.min_employees, plan.max_employees
    if lo is not None and hi is not None:
        return f"{lo:,}-{hi:,} employees"
    if lo is not None:
        return f"{lo:,}+ employees"
    return f"up to {hi:,} employees"


def evaluate_plan(plan: SubscriptionPlan, customer: CustomerProfile,
                  signals: list[RequirementSignal], recommended: list[str]) -> PlanEvaluation:
    hard, soft, satisfied, notes = [], [], [], []
    sat_ids, unmet_ids = [], []
    emp = customer.employee_count

    cap = plan.usage_limits.get("max_employees")
    if cap is not None and emp is not None and emp > cap:
        hard.append(f"Customer has {emp:,} employees; the plan's limit is {cap:,}.")

    in_range = None
    if emp is not None and (plan.min_employees is not None or plan.max_employees is not None):
        lo, hi = plan.min_employees or 0, plan.max_employees
        in_range = emp >= lo and (hi is None or emp <= hi)
        if not in_range:
            side = "below" if emp < lo else "above"
            notes.append(f"Customer size ({emp:,}) is {side} the plan's intended range ({_range_text(plan)}).")

    for s in signals:
        if satisfied_by(s, plan.included_features):
            satisfied.append(s.label)
            sat_ids.append(s.id)
        else:
            unmet_ids.append(s.id)
            tag = "customer data shows this need" if s.basis == "evidence" else "inferred need"
            (hard if s.basis == "evidence" else soft).append(f"Does not include: {s.label} ({tag}).")

    included = {n.lower() for n in plan.included_products}
    if included:
        for i, pname in enumerate(recommended):
            if pname.lower() not in included:
                (hard if i == 0 else soft).append(f"Does not include product: {pname}.")

    for key, limit in plan.usage_limits.items():
        if key != "max_employees" and limit is not None:
            notes.append(f"Plan limit {key.replace('_', ' ')} = {limit:,} cannot be checked (no usage data for this customer).")

    return PlanEvaluation(
        plan_name=plan.name, price_display=price_display(plan), annual_price=annual_price(plan),
        in_intended_range=in_range, hard_violations=hard, soft_gaps=soft, satisfied=satisfied,
        satisfied_ids=sat_ids, unmet_ids=unmet_ids, notes=notes,
    )


def _tier_key(e: PlanEvaluation, plan: SubscriptionPlan):
    return (e.annual_price is None, e.annual_price or 0.0, plan.min_employees or 0)


def recommend_subscription(company: CompanyProfile, customer: CustomerProfile,
                           signals: list[RequirementSignal],
                           recommended_product_names: list[str]) -> SubscriptionRecommendation:
    plans = company.subscription_plans
    evals = {p.name: evaluate_plan(p, customer, signals, recommended_product_names) for p in plans}
    by_name = {p.name: p for p in plans}
    ordered = sorted(plans, key=lambda p: _tier_key(evals[p.name], p))  # low tier -> high tier
    ordered_evals = [evals[p.name] for p in ordered]

    if customer.employee_count is None:
        return SubscriptionRecommendation(
            status="insufficient_data", plan_name=None, price_display=None, provisional=True,
            provisional_reasons=["Employee count is not available, so company scale cannot be matched to plan sizes and limits."],
            why_suitable=[], requirements_satisfied=[], limitations=[],
            why_not_higher=None, why_not_lower=None, plan_evaluations=ordered_evals,
        )

    def rank(p: SubscriptionPlan):
        e = evals[p.name]
        return (len(e.hard_violations), 0 if e.in_intended_range is not False else 1,
                len(e.soft_gaps), e.annual_price is None, e.annual_price or 0.0)

    best = min(ordered, key=rank)
    be = evals[best.name]
    idx = ordered.index(best)
    emp = customer.employee_count

    why = []
    if be.in_intended_range:
        why.append(f"Customer's {emp:,} employees fall within the plan's intended size ({_range_text(best)}).")
    if be.satisfied:
        why.append("Includes what the customer data points to: " + "; ".join(be.satisfied) + ".")
    if best.included_products and recommended_product_names:
        inc = [n for n in recommended_product_names if n.lower() in {x.lower() for x in best.included_products}]
        if inc:
            why.append("Covers recommended product(s): " + ", ".join(inc) + ".")
    cheaper_ok = [p for p in ordered[:idx] if not evals[p.name].hard_violations]
    if not be.hard_violations and idx > 0 and not cheaper_ok:
        why.append("No lower-priced plan meets the requirements above.")
    if not be.hard_violations and idx == 0:
        why.append("It is the lowest-priced plan that meets the requirements, so the customer is not over-sold.")

    limitations = list(be.soft_gaps) + list(be.hard_violations) + list(be.notes)

    lower = ordered[idx - 1] if idx > 0 else None
    higher = ordered[idx + 1] if idx < len(ordered) - 1 else None

    why_not_lower = None
    if lower:
        le = evals[lower.name]
        reasons = le.hard_violations + le.notes + le.soft_gaps
        why_not_lower = (f"{lower.name}: " + " ".join(reasons)) if reasons else (
            f"{lower.name} shows no blocking issue; consider it if budget is the priority.")
    elif len(ordered) > 1:
        why_not_lower = "This is the lowest-priced configured plan."

    why_not_higher = None
    if higher:
        he = evals[higher.name]
        resolved = [s.label for s in signals if s.id in be.unmet_ids and s.id in he.satisfied_ids]
        parts = []
        if he.in_intended_range is False and he.notes:
            parts.append(he.notes[0])
        if resolved:
            parts.append("It would also cover: " + "; ".join(resolved) + ". Consider it if those needs are confirmed.")
        else:
            parts.append("It would not resolve any requirement the recommended plan leaves open"
                         + (f" and costs more ({he.price_display})." if he.price_display else "."))
        why_not_higher = f"{higher.name}: " + " ".join(parts)
    elif len(ordered) > 1:
        why_not_higher = "This is the highest-priced configured plan."

    reasons = []
    if be.hard_violations:
        reasons.append("No configured plan meets every evidence-based requirement; this is the closest fit.")
    if be.soft_gaps or any(s.basis == "inferred" for s in signals):
        reasons.append("Some requirement signals are inferred from company size/footprint rather than confirmed.")
    if not signals:
        reasons.append("No requirements beyond company size could be derived (no known technologies), so feature fit was not checked.")
    if not recommended_product_names:
        reasons.append("No product reached the relevance threshold, so the plan choice reflects size and features only.")

    return SubscriptionRecommendation(
        status="no_suitable_plan" if be.hard_violations else "recommended",
        plan_name=best.name, price_display=price_display(best),
        provisional=bool(reasons), provisional_reasons=reasons,
        why_suitable=why, requirements_satisfied=be.satisfied, limitations=limitations,
        why_not_higher=why_not_higher, why_not_lower=why_not_lower,
        plan_evaluations=ordered_evals,
    )
