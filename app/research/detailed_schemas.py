"""Shapes for detailed (multi-agent) research: evidence, findings, agent outputs, report parts."""
from typing import Any, Literal

from pydantic import BaseModel, Field

Confidence = Literal["high", "medium", "low"]


class Evidence(BaseModel):
    """One retrieved document/page/result. Created only by tools, never by an LLM."""
    id: str
    tool: str
    kind: Literal["website_page", "tech_fingerprint", "search_result", "news_article", "job_posting"]
    title: str
    url: str | None = None
    source_name: str
    published_date: str | None = None  # ISO date when the source states one
    accessed_at: str
    excerpt: str
    first_party: bool = False  # fetched from the customer's own website
    simulated: bool = False
    meta: dict[str, Any] = Field(default_factory=dict)


class Finding(BaseModel):
    id: str
    agent: str
    category: str
    title: str
    description: str
    source_url: str | None
    source_name: str
    publication_date: str | None
    date_accessed: str
    confidence: Confidence
    relevance_to_product: str | None = None
    evidence: list[str] = Field(default_factory=list)  # supporting excerpts
    evidence_ids: list[str] = Field(default_factory=list)
    basis: Literal["reported", "heuristic", "ai"]  # reported = stated by a source; heuristic = rule-based; ai = LLM
    simulated: bool = False
    facts: dict[str, str] = Field(default_factory=dict)  # normalised facts used for conflict detection


class ToolUse(BaseModel):
    tool: str
    input: str
    ok: bool
    results: int = 0
    error: str | None = None
    simulated: bool = False
    optional: bool = False  # e.g. a guessed /about page that does not exist: not a real failure


class AgentExecution(BaseModel):
    agent: str
    role: str
    status: Literal["pending", "running", "completed", "partial", "failed", "skipped"]
    started_at: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None
    tools_used: list[ToolUse] = Field(default_factory=list)
    evidence_count: int = 0
    findings_count: int = 0
    llm_used: bool = False
    limitations: list[str] = Field(default_factory=list)
    error: str | None = None


class AgentOutput(BaseModel):
    agent: str
    status: Literal["completed", "partial", "failed", "skipped"]
    summary: str = ""
    findings: list[Finding] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    execution: AgentExecution | None = None
    extras: dict[str, Any] = Field(default_factory=dict)


class Opportunity(BaseModel):
    title: str
    description: str
    product_name: str
    matched_features: list[str] = Field(default_factory=list)
    finding_ids: list[str] = Field(default_factory=list)
    department: str | None = None
    confidence: Confidence
    basis: Literal["heuristic", "ai"]
    caveat: str = "Inference from public signals; not confirmed with the customer."


class SourceRef(BaseModel):
    n: int
    evidence_id: str
    title: str
    url: str | None
    source_name: str
    published_date: str | None
    accessed_at: str
    kind: str
    confidence: Confidence
    simulated: bool
    first_party: bool
    cited_by: list[str]


class Conflict(BaseModel):
    topic: str
    values: list[dict[str, str]]  # [{"value", "source", "finding_id"}]
    note: str


# ---- what an LLM may return (validated, then grounded against real evidence) ----
class LLMFinding(BaseModel):
    title: str
    description: str
    category: str = "general"
    evidence_ids: list[str] = Field(default_factory=list)
    confidence: Confidence = "medium"
    relevance_to_product: str | None = None
    facts: dict[str, str] = Field(default_factory=dict)


class LLMFindings(BaseModel):
    findings: list[LLMFinding] = Field(default_factory=list)
