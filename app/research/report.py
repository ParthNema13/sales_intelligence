"""Assembles the 13-section report. Every item carries a provenance label so facts,
calculations, inferences, AI interpretation and recommendations are never mixed up."""
from app.company.schemas import CompanyProfile
from app.customers.schemas import CustomerProfile
from app.research.schemas import (
    FinalReport, FitScore, Narrative, ProductMatch, Provenance as P, ReportItem as I,
    ReportSection, ResearchParameters, SubscriptionRecommendation,
)

ENRICH = "Customer enrichment data"
CONFIG = "Your company configuration"


def build_report(*, company: CompanyProfile, customer: CustomerProfile, meta: dict,
                 params: ResearchParameters, matches: list[ProductMatch], recommended: list[ProductMatch],
                 subscription: SubscriptionRecommendation | None, fit: FitScore,
                 narrative: Narrative | None) -> FinalReport:
    source = f"{ENRICH} ({meta.get('enrichment_provider') or 'unknown provider'})"
    sections: list[ReportSection] = []

    def add(key: str, title: str, items: list[I]):
        sections.append(ReportSection(key=key, title=title, items=items))

    top = recommended[0] if recommended else None

    # 1 Executive summary
    items = [I(text=(f"Customer fit score: {fit.overall:.1f}/100 ({fit.band}), confidence {fit.confidence}."
                     if fit.overall is not None else "Customer fit score could not be calculated: not enough data."),
               provenance=P.CALCULATED)]
    items.append(I(text=(f"Top product: {top.product_name} (relevance {top.relevance_score:.0f}/100)."
                         if top else "No product reached the relevance threshold for this customer."),
                   provenance=P.RECOMMENDATION))
    if subscription and subscription.plan_name:
        items.append(I(text=f"Suggested plan: {subscription.plan_name}" +
                       (f" ({subscription.price_display})" if subscription.price_display else "") +
                       (" - provisional." if subscription.provisional else "."), provenance=P.RECOMMENDATION))
    elif subscription:
        items.append(I(text="No plan could be recommended: employee count is missing.", provenance=P.RECOMMENDATION))
    if narrative and narrative.executive_summary:
        items.append(I(text=narrative.executive_summary, provenance=P.AI, source="AI interpretation"))
    add("executive_summary", "Executive Summary", items)

    # 2 Company overview (facts only)
    facts = []
    if meta.get("is_sample_data"):
        facts.append(I(text="This customer record is sample data seeded for testing; it is not a real company.", provenance=P.FACT, source="Seed script"))
    for label, value in [("Company", customer.company_name), ("Website", customer.domain),
                         ("Industry", customer.industry), ("Business category", customer.business_category),
                         ("Headquarters", customer.headquarters or customer.headquarters_country),
                         ("Description", customer.description)]:
        if value:
            facts.append(I(text=f"{label}: {value}", provenance=P.FACT, source=source))
    add("company_overview", "Customer Company Overview", facts)

    # 3 Size and business profile (facts)
    prof = []
    if customer.employee_count is not None:
        prof.append(I(text=f"Employees: {customer.employee_count:,}", provenance=P.FACT, source=source))
    for label, value in [("Business model", customer.business_model), ("Business maturity", customer.business_maturity)]:
        if value:
            prof.append(I(text=f"{label}: {value}", provenance=P.FACT, source=source))
    if customer.geographic_presence:
        prof.append(I(text="Geographic presence: " + ", ".join(customer.geographic_presence), provenance=P.FACT, source=source))
    if customer.known_technologies:
        prof.append(I(text="Known technologies: " + ", ".join(customer.known_technologies), provenance=P.FACT, source=source))
    if not prof:
        prof.append(I(text="No size or business-profile data is available.", provenance=P.FACT, source=source))
    add("size_business_profile", "Company Size and Business Profile", prof)

    # 4 ICP compatibility (calculated)
    icp_keys = {"industry_match", "company_size_match", "geographic_match", "icp_fit"}
    add("icp_compatibility", "ICP Compatibility", [
        I(text=f"{d.label}: " + (f"{d.score:.0f}/100 - {d.explanation}" if d.status == "evaluated" else f"not scored - {d.explanation}"),
          provenance=P.CALCULATED) for d in fit.dimensions if d.key in icp_keys])

    # 5 Product compatibility (calculated)
    add("product_compatibility", "Product Compatibility Analysis", [
        I(text=f"{m.product_name}: " + (f"relevance {m.relevance_score:.0f}/100. " if m.relevance_score is not None else "not scored. ")
          + m.explanation + (f" Use-case rationale ({m.rating_method}): {m.rating_rationale}" if m.rating_rationale else ""),
          provenance=P.CALCULATED) for m in matches])

    # 6 Recommended products
    rp = []
    for m in recommended:
        feats = "; ".join(f"{f.feature} (for: {f.requirement})" for f in m.matching_features[:4])
        rp.append(I(text=f"{m.product_name} - relevance {m.relevance_score:.0f}/100." + (f" Supporting features: {feats}." if feats else ""),
                    provenance=P.RECOMMENDATION))
    if not rp:
        rp.append(I(text="No product is recommended at this time; see Product Compatibility and Missing Information.", provenance=P.RECOMMENDATION))
    add("recommended_products", "Recommended Products", rp)

    # 7 + 8 Subscription
    if subscription is None:
        add("recommended_subscription", "Recommended Subscription",
            [I(text="Subscription analysis was disabled in the research parameters.", provenance=P.FACT)])
        add("reasons", "Reasons for Recommendations", rp[:1] if recommended else [])
    else:
        sub = []
        if subscription.plan_name:
            lead = "Closest available plan" if subscription.status == "no_suitable_plan" else "Recommended plan"
            sub.append(I(text=f"{lead}: {subscription.plan_name}" + (f" ({subscription.price_display})" if subscription.price_display else "") +
                         (" - PROVISIONAL" if subscription.provisional else ""), provenance=P.RECOMMENDATION))
        for r in subscription.provisional_reasons:
            sub.append(I(text=f"Provisional because: {r}", provenance=P.CALCULATED))
        if not sub:
            sub.append(I(text="No plan could be recommended.", provenance=P.RECOMMENDATION))
        add("recommended_subscription", "Recommended Subscription", sub)

        why = [I(text=t, provenance=P.RECOMMENDATION) for t in subscription.why_suitable]
        why += [I(text=f"Limitation: {t}", provenance=P.CALCULATED) for t in subscription.limitations]
        if subscription.why_not_lower:
            why.append(I(text=f"Why not a lower plan - {subscription.why_not_lower}", provenance=P.CALCULATED))
        if subscription.why_not_higher:
            why.append(I(text=f"Why not a higher plan - {subscription.why_not_higher}", provenance=P.CALCULATED))
        add("reasons", "Reasons for Recommendations", why)

    # 9 Opportunities
    opp = [I(text=f"{m.product_name}: potential use case - {uc} (matched against your product configuration; not confirmed with the customer)",
             provenance=P.INFERENCE) for m in recommended for uc in m.potential_use_cases]
    if narrative:
        opp += [I(text=f"{o.title}: {o.reasoning} [evidence: {', '.join(o.evidence_fields)}]", provenance=P.AI, source="AI interpretation")
                for o in narrative.opportunities]
    if not params.opportunities:
        opp = [I(text="Opportunity analysis was disabled in the research parameters.", provenance=P.FACT)]
    elif not opp:
        opp = [I(text="No opportunity could be supported by the available data.", provenance=P.FACT)]
    add("opportunities", "Potential Business Opportunities", opp)

    # 10 Pain points
    pains: list[I] = []
    if not params.pain_points:
        pains = [I(text="Pain-point analysis was disabled in the research parameters.", provenance=P.FACT)]
    else:
        industry = next((d for d in fit.dimensions if d.key == "industry_match"), None)
        matches_icp = (industry and industry.score is not None and industry.score >= 70) or (fit.overall or 0) >= 50
        if matches_icp:
            pains += [I(text=f"{p} - typical for your ICP; not confirmed for this customer.", provenance=P.INFERENCE, source=CONFIG)
                      for p in company.icp.pain_points]
        pains += [I(text=f"{p} - matched to the customer's description by keyword overlap; not confirmed.", provenance=P.INFERENCE)
                  for m in recommended for p in m.matched_problems]
        if narrative:
            pains += [I(text=f"{p.title}: {p.reasoning} [evidence: {', '.join(p.evidence_fields)}]", provenance=P.AI, source="AI interpretation")
                      for p in narrative.pain_points]
        if not pains:
            pains = [I(text="No pain points can be inferred: the customer does not clearly match your ICP or data is missing.", provenance=P.FACT)]
    add("pain_points", "Potential Customer Pain Points", pains)

    # 11 Missing information
    add("missing_information", "Missing Information",
        [I(text=t, provenance=P.FACT) for t in fit.missing_information])

    # 12 Sales approach
    sa: list[I] = []
    if not params.sales_approach:
        sa = [I(text="Sales-approach suggestions were disabled in the research parameters.", provenance=P.FACT)]
    else:
        if top:
            feats = ", ".join(f.feature for f in top.matching_features[:2])
            sa.append(I(text=f"Lead with {top.product_name}" + (f", highlighting {feats}." if feats else "."), provenance=P.RECOMMENDATION))
        if company.icp.decision_makers:
            sa.append(I(text="Likely decision-makers per your ICP: " + ", ".join(company.icp.decision_makers) + " (not verified for this customer).", provenance=P.INFERENCE, source=CONFIG))
        if subscription and subscription.plan_name:
            sa.append(I(text=f"Position the {subscription.plan_name} plan" + (" as a starting point, to be confirmed in discovery." if subscription.provisional else "."), provenance=P.RECOMMENDATION))
        if company.sales_strategy.value_proposition:
            sa.append(I(text=f"Your value proposition: {company.sales_strategy.value_proposition}", provenance=P.FACT, source=CONFIG))
        if company.sales_strategy.desired_call_to_action:
            sa.append(I(text=f"Suggested call to action: {company.sales_strategy.desired_call_to_action}", provenance=P.RECOMMENDATION, source=CONFIG))
        if fit.provisional:
            sa.append(I(text="Keep first contact exploratory: key information is missing (see Missing Information).", provenance=P.RECOMMENDATION))
        if narrative and narrative.sales_approach:
            sa.append(I(text=narrative.sales_approach, provenance=P.AI, source="AI interpretation"))
    add("sales_approach", "Suggested Sales Approach", sa)

    # 13 Fit score
    fs = [I(text=fit.explanation, provenance=P.CALCULATED)]
    if fit.formula:
        fs.append(I(text="Calculation: " + fit.formula, provenance=P.CALCULATED))
    for d in fit.dimensions:
        if d.status == "evaluated":
            fs.append(I(text=f"{d.label}: {d.score:.0f}/100, configured weight {d.weight:.2f}, effective weight {d.effective_weight:.2f}.", provenance=P.CALCULATED))
    add("fit_score", "Customer Fit Score", fs)

    return FinalReport(sections=sections)
