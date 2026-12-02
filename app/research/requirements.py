"""Derives *potential* customer requirements from profile data.

Nothing here is invented: every signal states its basis.
- "evidence": the customer's own enrichment data says so (e.g. known technologies).
- "inferred": a transparent rule over size/footprint (e.g. 1,000+ employees may need
  SSO and audit features). These are hypotheses and are labelled as such everywhere.
"""
from app.customers.schemas import CustomerProfile
from app.research.geo import place_terms
from app.research.schemas import RequirementSignal
from app.research.scoring_config import ENTERPRISE_HEADCOUNT, MULTI_REGION_MIN
from app.research.text import norm

MULTI_REGION_KEYWORDS = ["multi-region", "multi region", "global", "multi-currency", "localization", "regional", "data residency"]
ENTERPRISE_KEYWORDS = ["sso", "saml", "single sign-on", "audit", "role-based", "rbac", "sla", "dedicated", "enterprise"]


def derive_requirement_signals(customer: CustomerProfile,
                               extra_technologies: list[tuple[str, str | None, str]] | None = None) -> list[RequirementSignal]:
    """extra_technologies: (name, evidence_id, confidence) detected by detailed research. Medium/high
    confidence detections count as evidence; low-confidence ones are only hypotheses ("inferred")."""
    signals: list[RequirementSignal] = []

    for tech in customer.known_technologies:
        signals.append(RequirementSignal(
            id=f"integration:{norm(tech).replace(' ', '-')}",
            label=f"Integration with {tech}",
            basis="evidence",
            keywords=[tech.lower()],
            reason=f"{tech} appears in the customer's known technologies (enrichment data).",
            source_field="known_technologies",
        ))

    known = {norm(t) for t in customer.known_technologies}
    for name, ref, confidence in extra_technologies or []:
        if norm(name) in known:
            continue
        known.add(norm(name))
        signals.append(RequirementSignal(
            id=f"integration:{norm(name).replace(' ', '-')}",
            label=f"Integration with {name}",
            basis="evidence" if confidence in ("medium", "high") else "inferred",
            keywords=[name.lower()],
            reason=f"{name} was detected by detailed research ({confidence} confidence; see sources).",
            source_field="detailed_research", source_ref=ref))

    places = {t for p in customer.geographic_presence for t in [norm(p)] if t}
    if len(places) >= MULTI_REGION_MIN:
        signals.append(RequirementSignal(
            id="multi_region",
            label="Multi-region operation support",
            basis="inferred",
            keywords=MULTI_REGION_KEYWORDS,
            reason=f"Customer is present in {len(places)} countries/regions; multi-region support may matter.",
            source_field="geographic_presence",
        ))

    if customer.employee_count is not None and customer.employee_count >= ENTERPRISE_HEADCOUNT:
        signals.append(RequirementSignal(
            id="enterprise_governance",
            label="Enterprise access control and governance",
            basis="inferred",
            keywords=ENTERPRISE_KEYWORDS,
            reason=f"With {customer.employee_count:,} employees, organisations commonly need SSO, audit and role-based access (a hypothesis, not confirmed).",
            source_field="employee_count",
        ))
    return signals


def satisfied_by(signal: RequirementSignal, texts: list[str]) -> str | None:
    """Returns the first text (feature/integration/plan feature) that satisfies the signal."""
    for text in texts:
        low = text.lower()
        if any(k in low for k in signal.keywords):
            return text
    return None
