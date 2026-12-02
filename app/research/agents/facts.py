"""Small deterministic extractors shared by agents, plus the hedged product-link helper."""
import re

from app.company.schemas import CompanyProfile
from app.research.matching import _phrase_matches
from app.research.text import tokens

FOUNDED = re.compile(r"\b(?:founded|established|started|began)\s+(?:in\s+)?((?:19|20)\d{2})\b", re.I)
EMPLOYEES = re.compile(r"\b(\d{1,3}(?:,\d{3})+|\d{2,6})\+?\s+(?:employees|people|team members|colleagues|staff)\b", re.I)
HQ = re.compile(r"headquartered in ([A-Z][A-Za-z.' -]{2,40}?)(?:[.,;]| and |$)")


def extract_facts(text: str) -> dict[str, str]:
    facts: dict[str, str] = {}
    if m := FOUNDED.search(text):
        facts["founded_year"] = m.group(1)
    if m := EMPLOYEES.search(text):
        facts["employee_count"] = m.group(1).replace(",", "")
    if m := HQ.search(text):
        facts["headquarters"] = m.group(1).strip()
    return facts


def product_link(text: str, company: CompanyProfile) -> str | None:
    """Hedged, rule-based link between a signal's wording and a product use case (never a claim of need)."""
    toks = tokens(text)
    if not toks:
        return None
    for p in company.products:
        for phrase in p.target_use_cases + p.problems_solved:
            if _phrase_matches(phrase, toks):
                return f"May relate to {p.name} ('{phrase}'). This is a signal, not proof of a need."
    return None
