"""Customer profile as consumed by research (built from the stored customer document)."""
from pydantic import BaseModel, ConfigDict, Field

PROFILE_FIELDS = (
    "industry", "employee_count", "description", "business_model", "business_maturity",
    "business_category", "headquarters", "headquarters_country", "geographic_presence",
    "known_technologies",
)


class CustomerProfile(BaseModel):
    model_config = ConfigDict(extra="ignore")

    company_name: str = ""
    domain: str | None = None
    industry: str | None = None
    employee_count: int | None = Field(default=None, ge=0)
    description: str | None = None
    business_model: str | None = None
    business_maturity: str | None = None  # e.g. early-stage, growth, established
    business_category: str | None = None
    headquarters: str | None = None  # free text, e.g. "Austin, United States"
    headquarters_country: str | None = None
    geographic_presence: list[str] = Field(default_factory=list)  # countries/regions
    known_technologies: list[str] = Field(default_factory=list)  # from enrichment

    @classmethod
    def from_customer_doc(cls, doc: dict) -> "CustomerProfile":
        info = doc.get("basic_information") or {}
        data = {k: info[k] for k in PROFILE_FIELDS if info.get(k) not in (None, "", [])}
        return cls(company_name=doc.get("company_name", ""), domain=doc.get("domain"), **data)

    def present_fields(self) -> list[str]:
        return [f for f in PROFILE_FIELDS if getattr(self, f) not in (None, "", [])]

    @property
    def has_research_signal(self) -> bool:
        """At least one substantive field exists, so research has something to analyse."""
        return bool(self.present_fields())


class BasicInfoUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    industry: str | None = Field(default=None, max_length=120)
    employee_count: int | None = Field(default=None, ge=0, le=10_000_000)
    description: str | None = Field(default=None, max_length=2000)
    business_model: str | None = Field(default=None, max_length=120)
    business_maturity: str | None = Field(default=None, max_length=120)
    business_category: str | None = Field(default=None, max_length=120)
    headquarters: str | None = Field(default=None, max_length=160)
    headquarters_country: str | None = Field(default=None, max_length=80)
    geographic_presence: list[str] | None = Field(default=None, max_length=50)
    known_technologies: list[str] | None = Field(default=None, max_length=100)


class CustomerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company_name: str = Field(min_length=1, max_length=150)
    domain: str | None = Field(default=None, max_length=200)
    country: str | None = Field(default=None, max_length=80)
    external_company_id: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=2000)


class CustomerUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company_name: str | None = Field(default=None, min_length=1, max_length=150)
    domain: str | None = Field(default=None, max_length=200)
    external_company_id: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=2000)
    basic_information: BasicInfoUpdate | None = None
