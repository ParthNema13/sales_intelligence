import re

from app.research.agents.base import AgentContext, BaseAgent, EvidenceStore, make_finding
from app.research.agents.facts import product_link

DEPARTMENTS = [
    ("Data & Analytics", ["data engineer", "data scientist", "data analyst", "analytics", "machine learning", "ml engineer", "business intelligence", "bi analyst", "data platform", "data"]),
    ("Engineering", ["engineer", "developer", "software", "devops", "sre", "qa "]),
    ("Sales", ["sales", "account executive", "business development", "account manager"]),
    ("Marketing", ["marketing", "content", "seo", "growth"]),
    ("Operations & Logistics", ["operations", "logistics", "warehouse", "supply chain", "procurement", "customs"]),
    ("Finance", ["finance", "accountant", "accounting", "controller"]),
    ("Customer Success & Support", ["customer success", "customer support", "support", "customer service"]),
    ("Product & Design", ["product manager", "designer", "ux"]),
    ("People & HR", ["recruiter", "talent", "people partner", "hr "]),
]
LEADERSHIP = re.compile(r"\b(chief|vp|vice president|head of|director)\b", re.I)
EXPANSION = re.compile(r"regional|country manager|apac|emea|latam|international|new market|launch", re.I)


def classify_department(title: str) -> str | None:
    low = title.lower() + " "
    for dept, words in DEPARTMENTS:
        if any(w in low for w in words):
            return dept
    return None


class GrowthHiringAgent(BaseAgent):
    name = "growth_hiring"
    id_prefix = "H"
    role = "Identifies recent hiring activity, growing departments, new roles and expansion signals."
    allowed_tools = {"website", "job_search"}
    categories = ("hiring_activity", "department_growth", "new_role", "expansion_signal")
    llm_task = ("Interpret hiring evidence: which departments appear to be growing, what new roles or functions appear, and "
                "possible expansion signals. Explain what each signal might mean WITHOUT claiming it proves a specific need.")

    async def gather(self, ctx: AgentContext, tb, store: EvidenceStore) -> None:
        if ctx.domain:
            store.add_all([d for d in await tb.website.collect(ctx.domain, focus="careers") if d.meta.get("role") == "careers"])
        else:
            tb.website.notes.append("No website is on record for this customer, so its careers page was not read.")
        store.add_all(await tb.jobs.collect(ctx.customer.company_name))

    def _titles(self, store: EvidenceStore) -> dict[str, list]:
        """role title -> evidence items that contain it (deduplicated, case-insensitive)."""
        found: dict[str, tuple[str, list]] = {}
        for ev in store.of_kind("website_page", "job_posting"):
            for t in ev.meta.get("job_titles", []):
                key = t.lower().strip()
                found.setdefault(key, (t, []))[1].append(ev)
        return {t: evs for t, evs in found.values()}

    def extract(self, ctx, store: EvidenceStore, fid):
        titles = self._titles(store)
        claimed = [(e, e.meta["open_roles_claimed"]) for e in store.of_kind("job_posting") if e.meta.get("open_roles_claimed")]
        out = []
        if not titles and not claimed:
            return out
        all_evs = list({e.id: e for evs in titles.values() for e in evs}.values()) or [e for e, _ in claimed]
        claim_text = f" A job-search result claims {max(c for _, c in claimed)} open positions." if claimed else ""
        out.append(make_finding(
            fid=fid(), agent=self.name, category="hiring_activity",
            title=f"Hiring activity: {len(titles)} role title(s) identified",
            description=f"Role titles seen on the company's careers page and in public job-search results.{claim_text} "
                        "Counts are lower bounds from public pages and are not exhaustive.",
            evs=all_evs[:6], basis="heuristic", now=ctx.now))

        by_dept: dict[str, list[str]] = {}
        for t in titles:
            if dept := classify_department(t):
                by_dept.setdefault(dept, []).append(t)
        for dept, ts in sorted(by_dept.items(), key=lambda kv: -len(kv[1])):
            if len(ts) < 2:
                continue
            evs = list({e.id: e for t in ts for e in titles[t]}.values())
            shown = ", ".join(t.title() if t.islower() else t for t in ts[:5])
            out.append(make_finding(
                fid=fid(), agent=self.name, category="department_growth", title=f"{dept}: {len(ts)} open role(s) identified",
                description=f"Roles: {shown}. Several openings in one department can indicate investment there; it does not by itself show a specific need.",
                evs=evs[:4], basis="heuristic", now=ctx.now, relevance=product_link(" ".join(ts) + " " + dept, ctx.company)))
        for t, evs in titles.items():
            if LEADERSHIP.search(t) and len([f for f in out if f.category == "new_role"]) < 3:
                out.append(make_finding(fid=fid(), agent=self.name, category="new_role", title=f"Hiring for a senior role: {t}",
                                        description="A senior or leadership role is advertised, which may signal a new or expanding function.",
                                        evs=evs[:2], basis="reported", now=ctx.now, relevance=product_link(t, ctx.company)))
        exp = [(t, evs) for t, evs in titles.items() if EXPANSION.search(t)]
        if exp:
            out.append(make_finding(fid=fid(), agent=self.name, category="expansion_signal",
                                    title="Roles that suggest regional expansion",
                                    description="Advertised roles mention regions or markets: " + ", ".join(t for t, _ in exp[:4]) + ".",
                                    evs=list({e.id: e for _, evs in exp for e in evs}.values())[:3], basis="heuristic", now=ctx.now))
        return out

    def extras(self, ctx, store, findings):
        return {"departments": [f.title.split(":")[0] for f in findings if f.category == "department_growth"],
                "role_titles": list(self._titles(store))[:40]}

    def summarize(self, findings, store):
        d = [f for f in findings if f.category == "department_growth"]
        if not findings:
            return "No hiring evidence was found."
        return f"{len(findings)} finding(s); growing departments: {', '.join(f.title.split(':')[0] for f in d) or 'none identified'}."
