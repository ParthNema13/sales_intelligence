import asyncio
import time

import pytest

from app.customers.schemas import CustomerProfile
from app.research.agents.news_agent import NewsAgent
from app.research.orchestrator import run_detailed_research
from app.research.tools.base import ToolSet
from app.research.tools.simulated import SimulatedFetcher, SimulatedSearch
from tests.conftest import NOW, Concurrency, FakeFetcher, FakeSearch, RoutedLLM, make_company, toolset
from tests.test_agents import CUSTOMER, PAGES, search_handler

AGENTS = ["company_intelligence", "growth_hiring", "news_developments", "technology_operations", "business_opportunity", "report_generator"]
SECTION_KEYS = ["executive_summary", "company_overview", "business_model", "recent_developments", "hiring_growth",
                "technology_operational", "challenges", "opportunity_mapping", "recommended_subscription", "reasons",
                "decision_makers", "sales_approach", "evidence_sources", "confidence_gaps"]


def live(**kw):
    return toolset(FakeSearch(search_handler, **kw), FakeFetcher(PAGES, headers={"server": "cloudflare"}, **{k: v for k, v in kw.items()}))


async def run(ts=None, llm=None, customer=CUSTOMER, **kw):
    return await run_detailed_research(make_company(), customer, llm=llm, toolset=ts or live(), now=NOW, **kw)


def section(r, key):
    return next(s for s in r["final_report"]["sections"] if s["key"] == key)


async def test_six_agents_run_and_each_reports_execution_details():
    r = await run()
    assert [e["agent"] for e in r["agent_executions"]] == AGENTS
    for e in r["agent_executions"]:
        assert e["status"] in ("completed", "partial", "skipped") and e["started_at"] and e["duration_ms"] is not None and e["role"]
    assert r["agent_executions"][0]["tools_used"] and r["agent_executions"][2]["tools_used"][0]["tool"] == "news_search"
    assert [s["key"] for s in r["final_report"]["sections"]] == SECTION_KEYS


async def test_independent_agents_really_run_in_parallel():
    conc = Concurrency()
    ts = toolset(FakeSearch(search_handler, delay=0.15, conc=conc), FakeFetcher(PAGES, delay=0.15, conc=conc))
    t0 = time.monotonic()
    await run(ts)
    elapsed = time.monotonic() - t0
    assert conc.peak >= 3  # several agents were inside a tool call at the same moment
    assert elapsed < 0.15 * (len(ts.search.calls) + len(ts.fetcher.calls)) * 0.8  # far less than running one after another


async def test_parallel_agents_do_not_repeat_the_same_request():
    ts = toolset(FakeSearch(search_handler, delay=0.05), FakeFetcher(PAGES, delay=0.05))
    await run(ts)
    assert len(ts.fetcher.calls) == len(set(ts.fetcher.calls))  # each page fetched once, shared by all agents
    assert len(ts.search.calls) == len(set(ts.search.calls))


async def test_one_failing_agent_does_not_fail_the_run(monkeypatch):
    async def boom(self, ctx, tb, store):
        raise RuntimeError("news provider exploded")
    monkeypatch.setattr(NewsAgent, "gather", boom)
    r = await run()
    news = next(e for e in r["agent_executions"] if e["agent"] == "news_developments")
    assert news["status"] == "failed" and "exploded" in news["error"]
    assert next(e for e in r["agent_executions"] if e["agent"] == "business_opportunity")["status"] == "completed"
    gaps = " ".join(i["text"] for i in section(r, "confidence_gaps")["items"])
    assert "news_developments" in gaps and "failed" in gaps  # the report says what is missing
    assert "No recent developments were found" in section(r, "recent_developments")["items"][0]["text"]


async def test_slow_agent_times_out_without_blocking_others():
    class SlowSearch(FakeSearch):
        async def search(self, query, *, max_results=5, news=False, days=None):
            if news:
                await asyncio.sleep(5)
            return await super().search(query, max_results=max_results, news=news, days=days)
    ts = toolset(SlowSearch(search_handler), FakeFetcher(PAGES))
    t0 = time.monotonic()
    r = await run(ts, agent_timeout=0.3)
    assert time.monotonic() - t0 < 3
    news = next(e for e in r["agent_executions"] if e["agent"] == "news_developments")
    assert news["status"] == "failed" and "Timed out" in news["error"]
    assert next(e for e in r["agent_executions"] if e["agent"] == "company_intelligence")["findings_count"] > 0


async def test_progress_is_monotonic_and_reports_agent_states():
    seen = []
    async def on_progress(stage, pct, agents):
        seen.append((pct, stage, {a["agent"]: a["status"] for a in agents}))
    await run(on_progress=on_progress)
    pcts = [p for p, _, _ in seen]
    assert pcts == sorted(pcts) and pcts[0] <= 5 and 90 <= pcts[-1] <= 100
    assert any("running" in states.values() for _, _, states in seen)
    assert seen[-1][2]["report_generator"] == "completed"


async def test_tool_budget_caps_external_calls_and_is_reported():
    ts = live()
    r = await run(ts, max_searches=1, max_fetches=2)
    assert len(ts.search.calls) <= 1 and len(ts.fetcher.calls) <= 2
    gaps = " ".join(i["text"] for i in section(r, "confidence_gaps")["items"])
    assert "budget" in gaps


# ---------- report invariants ----------
async def test_every_sourced_statement_has_valid_source_references():
    r = await run()
    n_sources = len(r["sources"])
    assert [s["n"] for s in r["sources"]] == list(range(1, n_sources + 1))
    for key in ("company_overview", "recent_developments", "hiring_growth", "technology_operational"):
        for item in section(r, key)["items"]:
            if item["provenance"] != "fact" or item.get("source") == "Customer enrichment data" or item["text"].startswith(("No ", "Hiring counts")):
                continue
            assert item["refs"] and all(1 <= n <= n_sources for n in item["refs"]), item["text"]
    for sec in r["final_report"]["sections"]:
        for item in sec["items"]:
            assert all(1 <= n <= n_sources for n in item["refs"])
    assert len(section(r, "evidence_sources")["items"]) == n_sources


async def test_findings_carry_everything_the_spec_requires():
    r = await run()
    assert r["findings"]
    for f in r["findings"]:
        for key in ("title", "description", "source_url", "source_name", "publication_date", "date_accessed", "confidence",
                    "relevance_to_product", "evidence", "evidence_ids"):
            assert key in f
        assert f["confidence"] in ("high", "medium", "low") and f["date_accessed"].endswith("Z") and f["evidence"]
    news = next(f for f in r["findings"] if f["category"] == "expansion")
    assert news["source_url"] == "https://news.example.org/hub" and news["publication_date"] == "2026-10-15"


async def test_conflicting_evidence_is_flagged_not_silently_resolved():
    r = await run()  # the site says 7,000 people; enrichment says 4,800
    assert [c["topic"] for c in r["conflicts"]] == ["Employee count"]
    vals = {v["source"]: v["value"] for v in r["conflicts"][0]["values"]}
    assert vals["Customer enrichment data"] == "4,800" and "7000" in vals.values()
    text = " ".join(i["text"] for i in section(r, "confidence_gaps")["items"])
    assert "Conflicting evidence - Employee count" in text
    consistent = CustomerProfile(company_name="Atlas Freight", domain="atlas.com", industry="Logistics", employee_count=6900)
    assert (await run(customer=consistent))["conflicts"] == []  # within tolerance


async def test_duplicates_are_merged_and_sources_preserved():
    def dup_handler(q, news):
        h = search_handler(q, news)
        return h + h if news else h
    r = await run(toolset(FakeSearch(dup_handler), FakeFetcher(PAGES)))
    titles = [f["title"] for f in r["findings"] if f["category"] == "expansion"]
    assert len(titles) == len(set(titles)) == 1


async def test_report_never_presents_inference_or_ai_as_fact():
    r = await run(llm=RoutedLLM())
    labels = {i["provenance"] for s in r["final_report"]["sections"] for i in s["items"]}
    assert {"fact", "inference", "calculated", "recommendation", "ai_interpretation"} <= labels
    for item in section(r, "technology_operational")["items"]:
        assert item["provenance"] in ("inference", "ai_interpretation", "fact")  # tech detections are rule-based inferences
    tech_titles = [i for i in section(r, "technology_operational")["items"] if "Technology in use" in i["text"]]
    assert tech_titles and all(i["provenance"] == "inference" for i in tech_titles)
    for item in section(r, "challenges")["items"]:
        if item["provenance"] == "ai_interpretation":
            assert item["refs"]  # AI challenges must be grounded in cited findings
        assert "Ungrounded" not in item["text"]


async def test_llm_status_is_reported_honestly():
    assert (await run(llm=None))["llm"]["status"] == "not_configured"
    assert (await run(llm=RoutedLLM(), use_ai=False))["llm"]["status"] == "disabled"
    ok = await run(llm=RoutedLLM())
    assert ok["llm"]["status"] == "completed" and ok["llm"]["model"] == "fake-1"
    part = await run(llm=RoutedLLM(bad_agents=["news_developments"]))
    assert part["llm"]["status"] == "partial" and any("news_developments" in m or "AI" in m for m in part["llm"]["messages"])
    assert part["fit_score"]["overall"] is not None  # deterministic results unaffected


async def test_simulated_research_is_loudly_labelled_everywhere():
    sim = ToolSet(SimulatedSearch(NOW), SimulatedFetcher(), "simulated", "simulated", ["SIMULATED research mode"])
    cust = CustomerProfile(company_name="Atlas Freight Systems (sample)", domain="atlasfreight.example", industry="Logistics",
                           employee_count=4800, geographic_presence=["Netherlands", "United States", "Germany", "India", "Singapore"])
    r = await run(sim, customer=cust)
    assert r["simulated"] and r["tools"]["mode"] == "simulated"
    assert section(r, "executive_summary")["items"][0]["text"].startswith("SIMULATED DATA")
    assert all(f["simulated"] and f["confidence"] == "low" for f in r["findings"])
    assert all(s["simulated"] for s in r["sources"])
    assert all(i["source"] is None for i in section(r, "evidence_sources")["items"])  # no clickable link to a fake source
    assert "SIMULATED" in section(r, "evidence_sources")["items"][0]["text"]
    assert r["fit_score"]["overall"] is not None


async def test_customer_with_nothing_found_gets_an_honest_report():
    sim = ToolSet(SimulatedSearch(NOW), SimulatedFetcher(), "simulated", "simulated")
    cust = CustomerProfile(company_name="Quillbright Learning (sample)", domain="quillbright.example", industry="Education")
    r = await run(sim, customer=cust)
    assert r["findings"] == [] and r["sources"] == []
    assert "No sources were retrieved" in section(r, "evidence_sources")["items"][0]["text"]
    assert r["subscription_recommendation"]["status"] == "insufficient_data" and r["fit_score"]["confidence"] == "low"
