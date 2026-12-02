"""All tunable numbers of the research engine live here (or in env overrides)."""
from app.config import get_settings

# Fit-score dimensions: key -> label. Weights must be non-negative; they are
# re-normalised over the dimensions that are enabled AND have enough data.
FIT_DIMENSIONS = {
    "industry_match": "Industry match",
    "company_size_match": "Company size match",
    "geographic_match": "Geographic match",
    "icp_fit": "ICP fit (business model & maturity)",
    "product_feature_compatibility": "Product feature compatibility",
    "use_case_relevance": "Use-case relevance",
}

DEFAULT_FIT_WEIGHTS = {
    "industry_match": 0.20,
    "company_size_match": 0.20,
    "geographic_match": 0.10,
    "icp_fit": 0.10,
    "product_feature_compatibility": 0.20,
    "use_case_relevance": 0.20,
}

BAND_STRONG = 75.0      # overall >= this -> "strong"
BAND_MODERATE = 50.0    # overall >= this -> "moderate", else "weak"
CONFIDENCE_HIGH = 0.85  # share of enabled weight that could be evaluated
CONFIDENCE_MEDIUM = 0.60

# Customer-requirement signals (see requirements.py)
ENTERPRISE_HEADCOUNT = 1000
MULTI_REGION_MIN = 3

# Per-product relevance = weighted average of whichever components have data
PRODUCT_WEIGHTS = {"use_case": 0.5, "requirements": 0.3, "industry": 0.2}
PRODUCT_RECOMMEND_THRESHOLD = 60.0
MAX_RECOMMENDED_PRODUCTS = 3

# Qualitative use-case rating -> number (the mapping is fixed backend logic)
RATING_SCORES = {"strong": 100.0, "moderate": 65.0, "weak": 30.0, "none": 0.0}


def load_fit_weights() -> dict[str, float]:
    """Defaults, overridden by FIT_SCORE_WEIGHTS (env) for the keys it lists."""
    weights = dict(DEFAULT_FIT_WEIGHTS)
    override = get_settings().fit_score_weights
    if override:
        unknown = set(override) - set(FIT_DIMENSIONS)
        if unknown:
            raise ValueError(f"FIT_SCORE_WEIGHTS has unknown dimensions: {sorted(unknown)}")
        if any(v < 0 for v in override.values()):
            raise ValueError("FIT_SCORE_WEIGHTS values must be non-negative")
        weights.update(override)
    if sum(weights.values()) <= 0:
        raise ValueError("Fit-score weights must not all be zero")
    return weights
