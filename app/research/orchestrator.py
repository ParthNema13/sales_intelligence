"""Central orchestrator for detailed research (no database access: persistence is the caller's job).

  Phase A (parallel): company_intelligence, growth_hiring, news_developments, technology_operations
  Phase B           : business_opportunity (needs A's findings)
  Phase C           : report_generator

Every agent runs in isolation with its own timeout: one failing agent never fails the run; the report states
what is missing instead.
"""
import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone

from app.company.schemas import CompanyProfile
from app.customers.schemas import CustomerProfile
from app.research.agents.base import AgentContext, iso_now
from app.research.agents.company_agent import CompanyIntelligenceAgent
from app.research.agents.hiring_agent import GrowthHiringAgent
from app.research.agents.news_agent import NewsAgent
from app.research.agents.opportunity_agent import BusinessOpportunityAgent
from app.research.agents.report_agent import ReportAgent
from app.research.agents.technology_agent import TechnologyAgent
from app.research.detailed_schemas import AgentExecution, AgentOutput
from app.research.llm import LLMClient
from app.research.tools.base import RunState, ToolBudget, ToolSet

ProgressCallback = Callable[[str, int, list[dict]], Awaitable[None]]


async def _no_progress(stage: str, pct: int, agents: list[dict]) -> None:
    return None


def _failed(agent, role: str, error: str, started_at: str | None) -> AgentOutput:
    ex = AgentExecution(agent=agent.name, role=role, status="failed", started_at=started_at,
                        finished_at=iso_now(datetime.now(timezone.utc)), error=error[:200])
    return AgentOutput(agent=agent.name, status="failed", summary="This agent failed; the report is built without it.", execution=ex)


async def run_detailed_research(
    company: CompanyProfile, customer: CustomerProfile, *, llm: LLMClient | None, toolset: ToolSet,
    use_ai: bool = True, on_progress: ProgressCallback = _no_progress, agent_timeout: float = 120.0,
    max_searches: int = 14, max_fetches: int = 8, now: datetime | None = None,
) -> dict:
    now = now or datetime.now(timezone.utc)
    state = RunState(ToolBudget(max_searches, max_fetches), now)
    ctx = AgentContext(customer=customer, company=company, toolset=toolset, state=state, llm=llm, use_ai=use_ai)

    parallel = [CompanyIntelligenceAgent(), GrowthHiringAgent(), NewsAgent(), TechnologyAgent()]
    opportunity, reporter = BusinessOpportunityAgent(), ReportAgent()
    execs: dict[str, AgentExecution] = {
        a.name: AgentExecution(agent=a.name, role=a.role, status="pending") for a in [*parallel, opportunity, reporter]}
    done = {"pct": 3}

    async def progress(stage: str, pct: int | None = None) -> None:
        if pct is not None:
            done["pct"] = max(done["pct"], pct)
        await on_progress(stage, done["pct"], [e.model_dump() for e in execs.values()])

    async def run_agent(agent) -> AgentOutput:
        started = iso_now(datetime.now(timezone.utc))
        execs[agent.name] = execs[agent.name].model_copy(update={"status": "running", "started_at": started})
        await progress(f"{agent.name}: running")
        try:
            out = await asyncio.wait_for(agent.run(ctx), timeout=agent_timeout)
        except asyncio.TimeoutError:
            out = _failed(agent, agent.role, f"Timed out after {agent_timeout:.0f}s", started)
        except Exception as exc:  # noqa: BLE001 - isolate the failure to this agent
            out = _failed(agent, agent.role, f"{type(exc).__name__}: {exc}", started)
        execs[agent.name] = out.execution
        await progress(f"{agent.name}: {out.status}", done["pct"] + 17)
        return out

    await progress("starting", 3)
    outputs = list(await asyncio.gather(*(run_agent(a) for a in parallel)))
    ctx.prior = {o.agent: o for o in outputs}

    await progress("mapping opportunities", 72)
    opp_out = await run_agent(opportunity)
    ctx.prior[opp_out.agent] = opp_out
    if opp_out.status == "failed":  # the report needs the opportunity block; fall back to an empty, honest one
        raise RuntimeError(f"Opportunity analysis failed: {opp_out.execution.error}")

    await progress("writing report", 86)
    started = iso_now(datetime.now(timezone.utc))
    execs[reporter.name] = execs[reporter.name].model_copy(update={"status": "running", "started_at": started})
    report_out, built = await asyncio.wait_for(reporter.run(ctx), timeout=agent_timeout)
    execs[reporter.name] = report_out.execution
    await progress("report ready", 97)

    all_outputs = {**ctx.prior, reporter.name: report_out}
    x = opp_out.extras
    llm_msgs = [m for e in execs.values() for m in e.limitations if "AI " in m or "LLM" in m]
    used = sum(1 for e in execs.values() if e.llm_used)
    if not use_ai:
        llm_status = "disabled"
    elif llm is None:
        llm_status = "not_configured"
    elif used and not any("failed" in m for m in llm_msgs):
        llm_status = "completed"
    else:
        llm_status = "partial" if used else "failed"
    sources = built["sources"]
    return {
        "agent_executions": [execs[n].model_dump() for n in execs],
        "agent_results": {n: o.model_dump(exclude={"execution"}) for n, o in all_outputs.items()},
        "findings": [f.model_dump() for f in built["findings"]],
        "sources": [s.model_dump() for s in sources],
        "conflicts": [c.model_dump() for c in built["conflicts"]],
        "duplicates_removed": built["duplicates_removed"],
        "opportunities": x["opportunities"],
        "product_matches": x["product_matches"],
        "recommended_products": x["recommended_products"],
        "subscription_recommendation": x["subscription_recommendation"],
        "fit_score": x["fit_score"],
        "final_report": built["report"].model_dump(mode="json"),
        "llm": {"status": llm_status, "provider": getattr(llm, "provider", None), "model": getattr(llm, "model", None),
                "messages": list(dict.fromkeys(llm_msgs))},
        "tools": toolset.describe(),
        "simulated": any(s.simulated for s in sources) or toolset.simulated,
    }
