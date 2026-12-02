"""Product-to-requirement matching. Deterministic; the LLM only supplies an optional
qualitative use-case rating, which is mapped to a number by fixed rules."""
from dataclasses import dataclass

from app.company.schemas import CompanyProfile, Product
from app.customers.schemas import CustomerProfile
from app.research.requirements import satisfied_by
from app.research.schemas import (
    FeatureMatch, ProductMatch, RequirementSignal, ResearchParameters, UnmetRequirement,
)
from app.research.scoring_config import (
    MAX_RECOMMENDED_PRODUCTS, PRODUCT_RECOMMEND_THRESHOLD, PRODUCT_WEIGHTS, RATING_SCORES,
)
from app.research.text import tokens


@dataclass(frozen=True)
class UseCaseRating:
    rating: str  # strong | moderate | weak | none | unknown
    method: str  # ai | keyword | disabled
    rationale: str
    relevant_use_cases: tuple[str, ...] = ()
    matched_problems: tuple[str, ...] = ()


def _phrase_matches(phrase: str, customer_tokens: set[str]) -> bool:
    pt = tokens(phrase)
    if not pt:
        return False
    need = 1 if len(pt) <= 2 else 2
    return len(pt & customer_tokens) >= need


def keyword_use_case_rating(product: Product, customer: CustomerProfile, extra_text: str = "") -> UseCaseRating:
    """Baseline, LLM-free rating: overlap between the product's use cases / problems solved
    and the customer's descriptive text. Crude by design and labelled as such."""
    text = " ".join(p for p in [customer.industry, customer.business_category,
                                customer.business_model, customer.description, extra_text] if p)
    ctoks = tokens(text)
    if not ctoks:
        return UseCaseRating("unknown", "keyword",
                             "No descriptive text (industry, category, business model, description) to compare against.")
    use_cases = tuple(u for u in product.target_use_cases if _phrase_matches(u, ctoks))
    problems = tuple(p for p in product.problems_solved if _phrase_matches(p, ctoks))
    n = len(use_cases) + len(problems)
    rating = "strong" if n >= 2 else "moderate" if n == 1 else "weak"
    if n:
        rationale = (f"Keyword overlap with {n} configured use case(s)/problem(s): "
                     + "; ".join(list(use_cases) + list(problems)) + ".")
    else:
        rationale = "No keyword overlap found between the product's use cases and the available customer text."
    return UseCaseRating(rating, "keyword", rationale, use_cases, problems)


def _weighted(components: dict[str, float | None]) -> float | None:
    live = {k: v for k, v in components.items() if v is not None}
    if not live:
        return None
    total = sum(PRODUCT_WEIGHTS[k] for k in live)
    return round(sum(PRODUCT_WEIGHTS[k] * v for k, v in live.items()) / total, 1)


def match_products(
    company: CompanyProfile,
    signals: list[RequirementSignal],
    ratings: dict[str, UseCaseRating],
    industry_score: float | None,
    params: ResearchParameters,
) -> list[ProductMatch]:
    matches: list[ProductMatch] = []
    for product in company.products:
        texts = product.key_features + product.integrations
        satisfied, unmet, feature_matches = [], [], []
        for s in signals:
            hit = satisfied_by(s, texts)
            if hit:
                satisfied.append(s)
                feature_matches.append(FeatureMatch(feature=hit, requirement=s.label, basis=s.basis))
            else:
                unmet.append(UnmetRequirement(requirement=s.label, basis=s.basis))

        rating = ratings.get(product.name) or UseCaseRating("unknown", "disabled", "Not assessed.")
        use_case_score = (RATING_SCORES.get(rating.rating)
                          if params.use_case_relevance and rating.rating != "unknown" else None)
        coverage = (100.0 * len(satisfied) / len(signals)
                    if signals and params.product_feature_compatibility else None)
        components = {
            "use_case": use_case_score,
            "requirements": coverage,
            "industry": industry_score if params.industry_match else None,
        }
        relevance = _weighted(components)

        parts = []
        if use_case_score is not None:
            parts.append(f"use-case relevance {rating.rating} ({rating.method}) = {use_case_score:.0f}")
        if coverage is not None:
            parts.append(f"requirement coverage {len(satisfied)}/{len(signals)} = {coverage:.0f}")
        if components["industry"] is not None:
            parts.append(f"industry match = {components['industry']:.0f}")
        explanation = (
            "Not enough customer information to score this product." if relevance is None else
            f"Relevance {relevance:.0f}/100, a weighted average of " + "; ".join(parts) +
            f" (weights: " + ", ".join(f"{k} {w:.1f}" for k, w in PRODUCT_WEIGHTS.items()) + ")."
        )
        matches.append(ProductMatch(
            product_name=product.name,
            relevance_score=relevance,
            use_case_rating=rating.rating,
            rating_method=rating.method,
            rating_rationale=rating.rationale,
            matching_features=feature_matches,
            potential_use_cases=list(rating.relevant_use_cases),
            matched_problems=list(rating.matched_problems),
            unmet_requirements=unmet,
            components=components,
            explanation=explanation,
        ))
    matches.sort(key=lambda m: (m.relevance_score is None, -(m.relevance_score or 0)))
    return matches


def recommended_products(matches: list[ProductMatch]) -> list[ProductMatch]:
    return [m for m in matches
            if m.relevance_score is not None and m.relevance_score >= PRODUCT_RECOMMEND_THRESHOLD
            ][:MAX_RECOMMENDED_PRODUCTS]
