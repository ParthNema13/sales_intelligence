"""Pydantic read-models for the registered company's configuration.

These define the contract that the company-configuration phase will write to and
that the research engine reads. Unknown fields are ignored so the configuration
form can grow without breaking research.

Every model also repairs common LLM output slips before validation (see _Lenient),
so a small model returning "" for a number or a comma-separated string for a list
does not make the whole profile fail.
"""
import re
import types
from typing import Literal, Union, get_args, get_origin

from pydantic import BaseModel, ConfigDict, Field, model_validator


def _kind(ann):
    """Classify a field annotation: 'list', 'dict', 'number', 'literal', 'model', 'str' (None otherwise)."""
    origin = get_origin(ann)
    if origin in (Union, types.UnionType):
        args = [a for a in get_args(ann) if a is not type(None)]
        return _kind(args[0]) if len(args) == 1 else None
    if origin is Literal:
        return "literal"
    if origin in (list, set, tuple) or ann in (list, set, tuple):
        return "list"
    if origin is dict or ann is dict:
        return "dict"
    if ann in (int, float):
        return "number"
    if ann is str:
        return "str"
    if isinstance(ann, type) and issubclass(ann, BaseModel):
        return "model"
    return None


def _to_int(v):
    """Best-effort integer from an int, float or a string like '50' or '1,000 users'. None if impossible."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(v)
    if isinstance(v, str):
        m = re.search(r"\d[\d,]*", v)
        return int(m.group().replace(",", "")) if m else None
    return None


class _Lenient(BaseModel):
    """Ignores unknown fields and fixes common LLM output slips before validation:
    "" or null where a number/list/dict/object is expected, comma-separated strings
    where a list is expected, numeric strings, and wrong-case enum values."""
    model_config = ConfigDict(extra="ignore")

    @model_validator(mode="before")
    @classmethod
    def _coerce_llm_output(cls, data):
        if not isinstance(data, dict):
            return data
        data = dict(data)
        for name, field in cls.model_fields.items():
            if name not in data:
                continue
            value, kind = data[name], _kind(field.annotation)

            if kind == "list":
                if value is None or (isinstance(value, str) and not value.strip()):
                    data[name] = []
                elif isinstance(value, str):
                    data[name] = [p.strip() for p in re.split(r"[,;\n]", value) if p.strip()]

            elif kind == "dict":
                if value is None or value == "":
                    data[name] = {}

            elif kind == "number":
                if isinstance(value, str):
                    cleaned = value.replace(",", "").strip()
                    try:
                        data[name] = float(cleaned) if "." in cleaned else int(cleaned)
                    except ValueError:
                        data.pop(name)  # "", "49 USD", ... -> field default (None)

            elif kind == "literal":
                allowed = get_args(field.annotation)
                if isinstance(value, str) and value.strip().lower() in allowed:
                    data[name] = value.strip().lower()
                elif value is None or isinstance(value, str):
                    data.pop(name)  # unknown/empty value -> field default

            elif kind == "model":
                if not isinstance(value, dict):
                    data.pop(name)  # "" / null / text instead of an object -> default object

            elif kind == "str":
                if value is None:
                    data.pop(name)  # null for a plain text field -> default ""
        return data


class Product(_Lenient):
    name: str
    description: str = ""
    problems_solved: list[str] = Field(default_factory=list)
    key_features: list[str] = Field(default_factory=list)
    target_use_cases: list[str] = Field(default_factory=list)
    competitive_advantages: list[str] = Field(default_factory=list)
    integrations: list[str] = Field(default_factory=list)


class SubscriptionPlan(_Lenient):
    name: str
    price: float | None = None
    currency: str = "USD"
    billing_frequency: Literal["monthly", "quarterly", "annual", "one_time"] = "monthly"
    included_features: list[str] = Field(default_factory=list)
    # Hard caps, e.g. {"max_employees": 250, "max_users": 50}. Only max_employees can be
    # checked against customer data; other limits are reported as unverified.
    usage_limits: dict[str, int | None] = Field(default_factory=dict)
    # Intended customer size as numbers (soft guidance, unlike usage_limits).
    min_employees: int | None = None
    max_employees: int | None = None
    intended_customer_size: str = ""
    ideal_use_cases: list[str] = Field(default_factory=list)
    upgrade_conditions: str = ""
    # Products the plan covers. Empty = all products.
    included_products: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _normalize_usage_limits(cls, data):
        """Flatten nested limits the model may invent, e.g. {"employees": {"min": 0, "max": 50}}
        becomes {"min_employees": 0, "max_employees": 50}; numeric strings become ints."""
        if not isinstance(data, dict):
            return data
        limits = data.get("usage_limits")
        if not isinstance(limits, dict):
            return data
        clean: dict[str, int | None] = {}
        for key, val in limits.items():
            key = re.sub(r"\s+", "_", str(key).strip().lower())
            if isinstance(val, dict):
                for sub, subval in val.items():
                    num = _to_int(subval)
                    if num is not None:
                        clean[f"{str(sub).strip().lower()}_{key}"] = num
            else:
                clean[key] = _to_int(val)
        data = dict(data)
        data["usage_limits"] = clean
        return data


class ICP(_Lenient):
    target_industries: list[str] = Field(default_factory=list)
    min_employees: int | None = None
    max_employees: int | None = None
    target_regions: list[str] = Field(default_factory=list)
    target_business_models: list[str] = Field(default_factory=list)
    target_business_maturity: list[str] = Field(default_factory=list)
    decision_makers: list[str] = Field(default_factory=list)
    pain_points: list[str] = Field(default_factory=list)
    revenue_range: str = ""


class SalesStrategy(_Lenient):
    value_proposition: str = ""
    main_selling_points: list[str] = Field(default_factory=list)
    common_objections: list[str] = Field(default_factory=list)
    competitor_alternatives: list[str] = Field(default_factory=list)
    preferred_tone: str = ""
    desired_call_to_action: str = ""


class CompanyProfile(_Lenient):
    company_name: str = ""
    website: str | None = None
    company_description: str | None = None
    industry: str | None = None
    headquarters: str | None = None
    year_established: int | None = None
    employee_count: int | None = None
    company_stage: str | None = None
    markets: list[str] = Field(default_factory=list)
    products: list[Product] = Field(default_factory=list)
    subscription_plans: list[SubscriptionPlan] = Field(default_factory=list)
    icp: ICP = Field(default_factory=ICP)
    sales_strategy: SalesStrategy = Field(default_factory=SalesStrategy)

    def configuration_gaps(self) -> list[str]:
        gaps = []
        if not self.products:
            gaps.append("No products are configured.")
        if not self.subscription_plans:
            gaps.append("No subscription plans are configured.")
        return gaps

    @property
    def ready_for_research(self) -> bool:
        return not self.configuration_gaps()