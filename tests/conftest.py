import os

os.environ.setdefault("JWT_SECRET_KEY", "test-secret-test-secret-test-secret-0123456789")

import pytest

from app.company.schemas import CompanyProfile
from app.customers.schemas import CustomerProfile
from app.research.pipeline import generate_general_research
from app.research.schemas import ResearchParameters
from app.research.scoring_config import DEFAULT_FIT_WEIGHTS
from app.utils.sample_data import SAMPLE_COMPANY, SAMPLE_CUSTOMERS


def make_company(**overrides) -> CompanyProfile:
    return CompanyProfile.model_validate({"company_name": "Acme", **SAMPLE_COMPANY, **overrides})


def sample_profile(prefix: str) -> CustomerProfile:
    c = next(c for c in SAMPLE_CUSTOMERS if c["company_name"].startswith(prefix))
    return CustomerProfile.from_customer_doc(
        {"company_name": c["company_name"], "domain": c["domain"], "basic_information": c["basic_information"]})


async def run_research(company, customer, params=None, llm=None, weights=None):
    return await generate_general_research(
        company, customer, params or ResearchParameters(), {"enrichment_provider": "sample-seed", "is_sample_data": True},
        llm=llm, weights=weights or dict(DEFAULT_FIT_WEIGHTS))


class FakeLLM:
    """Scripted LLM: returns queued replies in order and records every prompt it was given."""
    provider, model = "fake", "fake-1"

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    async def complete(self, system, user, *, max_tokens=1800):
        self.calls.append((system, user))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def company():
    return make_company()


# ---------- fakes for detailed research ----------
import asyncio
import json as _json
import re as _re
from datetime import datetime, timezone

from app.research.tools.base import FetchedPage, SearchHit, ToolError, ToolSet

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


class Concurrency:
    """Tracks how many fake tool calls were in flight at once (proves agents really run in parallel)."""
    def __init__(self):
        self.current = self.peak = 0

    async def hold(self, delay):
        self.current += 1
        self.peak = max(self.peak, self.current)
        await asyncio.sleep(delay)
        self.current -= 1


class FakeFetcher:
    simulated = False

    def __init__(self, pages: dict[str, str] | None = None, headers=None, delay=0.0, conc: Concurrency | None = None):
        self.pages, self.headers, self.delay, self.conc, self.calls = pages or {}, headers or {}, delay, conc, []

    async def fetch(self, url: str) -> FetchedPage:
        self.calls.append(url)
        if self.conc:
            await self.conc.hold(self.delay)
        elif self.delay:
            await asyncio.sleep(self.delay)
        key = url.split("://", 1)[-1].rstrip("/")
        for k, html in self.pages.items():
            if key == k.rstrip("/"):
                return FetchedPage(url=url, final_url=url, status=200, headers=self.headers, html=html)
        raise ToolError("HTTP 404")


class FakeSearch:
    provider, simulated = "fake", False

    def __init__(self, handler=None, delay=0.0, conc: Concurrency | None = None):
        self.handler, self.delay, self.conc, self.calls = handler or (lambda q, news: []), delay, conc, []

    async def search(self, query, *, max_results=5, news=False, days=None):
        self.calls.append((query, news))
        if self.conc:
            await self.conc.hold(self.delay)
        elif self.delay:
            await asyncio.sleep(self.delay)
        return self.handler(query, news)


def hit(title, snippet, url="https://news.example.org/a", date=None, source="news.example.org"):
    return SearchHit(title=title, url=url, snippet=snippet, published_date=date, source_name=source)


def toolset(search=None, fetcher=None, mode="live") -> ToolSet:
    return ToolSet(search, fetcher, mode, "fake")


class RoutedLLM:
    """A scripted LLM that answers every agent by inspecting its prompt (agents run in parallel, so call
    order is not deterministic). Each evidence agent returns one finding citing the first real evidence id."""
    provider, model = "fake", "fake-1"

    def __init__(self, bad_agents=(), extra=None):
        self.calls, self.bad, self.extra = [], set(bad_agents), extra or {}

    async def complete(self, system, user, *, max_tokens=1800):
        self.calls.append((system, user))
        for name in self.bad:
            if name in system:
                return "not json at all"
        if "Business Opportunity Agent" in system:
            ids = _re.findall(r'"id": "([a-z_]+-\d+)"', user)
            return _json.dumps(self.extra.get("opportunity") or {
                "opportunities": [{"title": "Reporting consolidation", "description": "Hiring may point to reporting growth.",
                                   "product_name": "InsightHub Analytics", "matched_features": ["Scheduled reports", "Not a real feature"],
                                   "finding_ids": ids[:1] + ["bogus-9"], "department": None, "confidence": "high"},
                                  {"title": "Invented", "description": "x", "product_name": "Ghost Product", "finding_ids": ids[:1]}],
                "departments": ["Data & Analytics", "Underwater Basket Weaving"], "decision_makers": ["Head of Data", "Emperor"]})
        if "Report Generator" in system:
            ids = _re.findall(r'"id": "([a-z_]+-\d+)"', user)
            return _json.dumps({"executive_summary": "AI summary of the prospect.", "sales_approach": "Offer a short walkthrough.",
                                "challenges": [{"title": "Fragmented reporting", "reasoning": "Signals suggest it.", "finding_ids": ids[:1]},
                                               {"title": "Ungrounded", "reasoning": "No evidence.", "finding_ids": ["nope-1"]}]})
        ev = _re.findall(r'"id": "([A-Z]\d+)"', user)
        cats = _re.search(r"category must be one of: ([a-z_, ]+)\.", system).group(1).split(", ")
        findings = [{"title": "AI interpretation", "description": "It may matter.", "category": cats[0], "evidence_ids": ev[:1],
                     "confidence": "high", "relevance_to_product": None, "facts": {}, "source_url": "https://evil.example/x"},
                    {"title": "Uncited claim", "description": "No evidence.", "category": cats[0], "evidence_ids": ["Z99"], "confidence": "high"},
                    {"title": "Off-topic", "description": "Wrong category.", "category": "astrology", "evidence_ids": ev[:1]}] if ev else []
        return _json.dumps({"findings": findings})
