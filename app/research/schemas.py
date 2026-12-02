"""Structured shapes for research input, intermediate results and the stored report."""
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.research.scoring_config import FIT_DIMENSIONS


# ---------- parameters ----------
class ResearchParameters(BaseModel):
    """The fixed research framework. Defaults = the standard configuration."""

    # Company profile
    industry_match: bool = True
    company_size_match: bool = True
    geographic_match: bool = True
    icp_fit: bool = True  # business model + business maturity
    # Product compatibility
    product_feature_compatibility: bool = True
    use_case_relevance: bool = True
    # Subscription compatibility
    subscription_analysis: bool = True
    # Business opportunity
    pain_points: bool = True
    opportunities: bool = True
    sales_approach: bool = True
    use_ai: bool = True  # AI interpretation, only if an LLM is configured

    @model_validator(mode="after")
    def _one_dimension(self):
        if not self.enabled_dimensions():
            raise ValueError("Enable at least one fit-score dimension")
        return self

    def enabled_dimensions(self) -> list[str]:
        return [k for k in FIT_DIMENSIONS if getattr(self, k)]


class CreateResearchRequest(BaseModel):
    parameters: ResearchParameters | None = None


class DetailedResearchRequest(BaseModel):
    use_ai: bool = True  # AI interpretation, only if an LLM is configured


# ---------- requirement signals ----------
class RequirementSignal(BaseModel):
    """A potential customer need derived from profile data, with its basis made explicit."""
    id: str
    label: str
    basis: Literal["evidence", "inferred"]  # evidence = stated in enrichment data
    keywords: list[str]
    reason: str
    source_field: str
    source_ref: str | None = None  # evidence id when the signal comes from detailed research


# ---------- fit score ----------
class DimensionResult(BaseModel):
    key: str
    label: str
    weight: float  # configured weight
    effective_weight: float | None = None  # after re-normalisation; None if not scored
    score: float | None = None  # 0-100
    status: Literal["evaluated", "insufficient_data", "disabled"]
    explanation: str
    inputs: dict[str, Any] = Field(default_factory=dict)


class FitScore(BaseModel):
    overall: float | None
    band: Literal["strong", "moderate", "weak", "unscored"]
    confidence: Literal["high", "medium", "low"]
    coverage: float  # share of enabled weight that could be evaluated (0-1)
    provisional: bool
    dimensions: list[DimensionResult]
    missing_information: list[str]
    explanation: str
    formula: str


# ---------- product matching ----------
class FeatureMatch(BaseModel):
    feature: str
    requirement: str
    basis: Literal["evidence", "inferred"]


class UnmetRequirement(BaseModel):
    requirement: str
    basis: Literal["evidence", "inferred"]


class ProductMatch(BaseModel):
    product_name: str
    relevance_score: float | None
    use_case_rating: Literal["strong", "moderate", "weak", "none", "unknown"]
    rating_method: Literal["ai", "keyword", "disabled"]
    rating_rationale: str
    matching_features: list[FeatureMatch]
    potential_use_cases: list[str]
    matched_problems: list[str] = Field(default_factory=list)
    unmet_requirements: list[UnmetRequirement]
    components: dict[str, float | None]
    explanation: str


# ---------- subscription ----------
class PlanEvaluation(BaseModel):
    plan_name: str
    price_display: str | None
    annual_price: float | None
    in_intended_range: bool | None
    hard_violations: list[str]
    soft_gaps: list[str]
    satisfied: list[str]
    satisfied_ids: list[str] = Field(default_factory=list)
    unmet_ids: list[str] = Field(default_factory=list)
    notes: list[str]


class SubscriptionRecommendation(BaseModel):
    status: Literal["recommended", "no_suitable_plan", "insufficient_data"]
    plan_name: str | None
    price_display: str | None
    provisional: bool
    provisional_reasons: list[str]
    why_suitable: list[str]
    requirements_satisfied: list[str]
    limitations: list[str]
    why_not_higher: str | None
    why_not_lower: str | None
    plan_evaluations: list[PlanEvaluation]


# ---------- AI outputs (validated before use) ----------
class UseCaseAssessment(BaseModel):
    product_name: str
    rating: Literal["strong", "moderate", "weak", "none"]
    rationale: str = ""
    evidence_fields: list[str] = Field(default_factory=list)
    relevant_use_cases: list[str] = Field(default_factory=list)


class UseCaseAssessments(BaseModel):
    assessments: list[UseCaseAssessment]


class NarrativeItem(BaseModel):
    title: str
    reasoning: str
    evidence_fields: list[str] = Field(default_factory=list)


class Narrative(BaseModel):
    executive_summary: str = ""
    opportunities: list[NarrativeItem] = Field(default_factory=list)
    pain_points: list[NarrativeItem] = Field(default_factory=list)
    sales_approach: str = ""


# ---------- report ----------
class Provenance(str, Enum):
    FACT = "fact"  # taken from enrichment data or company configuration
    CALCULATED = "calculated"  # deterministic backend calculation
    INFERENCE = "inference"  # rule-based inference, not verified
    AI = "ai_interpretation"  # produced by the LLM, validated and grounded
    RECOMMENDATION = "recommendation"


class ReportItem(BaseModel):
    text: str
    provenance: Provenance
    source: str | None = None
    refs: list[int] = Field(default_factory=list)  # numbers in the report's source list (detailed research)


class ReportSection(BaseModel):
    key: str
    title: str
    items: list[ReportItem]


class FinalReport(BaseModel):
    sections: list[ReportSection]
