"""Tool-layer foundations: normalised documents, budgets, rate limiting, per-agent tool access.

Tools only RETRIEVE. Agents interpret. An agent only receives the tools it is allowed to use
(see ToolSet.for_agent), so e.g. the news agent cannot fetch arbitrary pages.
"""
import asyncio
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from pydantic import BaseModel, Field

from app.research.detailed_schemas import ToolUse

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_text(value: str | None, limit: int) -> str:
    """Retrieved web content is untrusted: strip control chars, collapse whitespace, cap length."""
    text = re.sub(r"\s+", " ", _CONTROL.sub(" ", value or "")).strip()
    return text[:limit]


class ToolError(Exception):
    pass


class ToolNotAllowed(ToolError):
    pass


class ToolBudgetExceeded(ToolError):
    pass


class ToolDoc(BaseModel):
    """What a tool returns; the agent's EvidenceStore turns it into numbered Evidence."""
    tool: str
    kind: str
    title: str
    url: str | None = None
    source_name: str
    published_date: str | None = None
    excerpt: str
    first_party: bool = False
    simulated: bool = False
    meta: dict[str, Any] = Field(default_factory=dict)


@dataclass
class SearchHit:
    title: str
    url: str
    snippet: str
    published_date: str | None
    source_name: str
    simulated: bool = False


class SearchTool(Protocol):
    provider: str
    simulated: bool

    async def search(self, query: str, *, max_results: int = 5, news: bool = False,
                     days: int | None = None) -> list[SearchHit]: ...


@dataclass
class FetchedPage:
    url: str
    final_url: str
    status: int
    headers: dict[str, str]
    html: str
    truncated: bool = False
    simulated: bool = False


class PageFetcher(Protocol):
    simulated: bool

    async def fetch(self, url: str) -> FetchedPage: ...


class RateLimiter:
    """Minimum interval between calls per key (e.g. per host)."""

    def __init__(self, min_interval: float):
        self.min_interval = min_interval
        self._next: dict[str, float] = {}
        self._lock = asyncio.Lock()

    async def wait(self, key: str) -> None:
        async with self._lock:
            now = time.monotonic()
            start = max(now, self._next.get(key, 0.0))
            self._next[key] = start + self.min_interval
        if start > now:
            await asyncio.sleep(start - now)


class ToolBudget:
    """Caps external calls per research run (cost and politeness)."""

    def __init__(self, searches: int, fetches: int):
        self.limits = {"search": searches, "fetch": fetches}
        self.used = {"search": 0, "fetch": 0}

    def consume(self, kind: str) -> None:
        if self.used[kind] >= self.limits[kind]:
            raise ToolBudgetExceeded(f"{kind} budget of {self.limits[kind]} calls reached for this run")
        self.used[kind] += 1


class ToolRecorder:
    def __init__(self):
        self.uses: list[ToolUse] = []

    def record(self, tool: str, input: str, ok: bool, results: int = 0, error: str | None = None,
               simulated: bool = False, optional: bool = False) -> None:
        self.uses.append(ToolUse(tool=tool, input=sanitize_text(input, 200), ok=ok, results=results,
                                 error=sanitize_text(error, 200) if error else None, simulated=simulated, optional=optional))


@dataclass
class RunState:
    """Shared by all agents of one run: budget plus caches so two agents never fetch the same thing twice."""
    budget: ToolBudget
    now: datetime
    pages: dict[str, Any] = field(default_factory=dict)
    searches: dict[tuple, Any] = field(default_factory=dict)


class _Denied:
    def __init__(self, agent: str, tool: str):
        self._agent, self._tool = agent, tool

    def __getattr__(self, item):
        raise ToolNotAllowed(f"Agent '{self._agent}' is not allowed to use the '{self._tool}' tool")


class AgentToolbox:
    def __init__(self, agent: str, allowed: set[str], toolset: "ToolSet", state: RunState, recorder: ToolRecorder):
        from app.research.tools.collectors import JobListingsTool, NewsTool, WebsiteTool, WebSearchTool
        make = lambda name, cls: cls(toolset, state, recorder) if name in allowed else _Denied(agent, name)  # noqa: E731
        self.website = make("website", WebsiteTool)
        self.news = make("news_search", NewsTool)
        self.jobs = make("job_search", JobListingsTool)
        self.search = make("web_search", WebSearchTool)
        self._recorder = recorder
        self._notes: list[str] = []

    def limitations(self) -> list[str]:
        """Human-readable reasons something could not be done (unavailable tool, budget, failures)."""
        notes: list[str] = []
        for tool in (self.website, self.news, self.jobs, self.search):
            if not isinstance(tool, _Denied):
                notes.extend(tool.notes)
        return list(dict.fromkeys(notes))


@dataclass
class ToolSet:
    """The research tools available in this deployment, and how honest we are about them."""
    search: SearchTool | None
    fetcher: PageFetcher | None
    mode: str  # "live" | "limited" | "simulated" | "none"
    provider: str
    notes: list[str] = field(default_factory=list)

    @property
    def simulated(self) -> bool:
        return self.mode == "simulated"

    def describe(self) -> dict:
        return {"mode": self.mode, "provider": self.provider, "notes": self.notes,
                "web_search": self.search is not None, "website": self.fetcher is not None}

    def for_agent(self, agent: str, allowed: set[str], state: RunState, recorder: ToolRecorder) -> AgentToolbox:
        return AgentToolbox(agent, allowed, self, state, recorder)
