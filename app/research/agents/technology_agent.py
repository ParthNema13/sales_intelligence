from app.research.agents.base import AgentContext, BaseAgent, EvidenceStore, make_finding
from app.research.tools.techdetect import TECH_TERMS, find_tech_mentions

TERM_CATEGORY = {n: c for n, c in TECH_TERMS}
TERM_CATEGORY["PostgreSQL"] = "Database"
ALIASES = {"postgres": "postgresql", "gcp": "google cloud"}


def _canon(name: str) -> str:
    low = name.lower().strip()
    return ALIASES.get(low, low)


class TechnologyAgent(BaseAgent):
    name = "technology_operations"
    id_prefix = "T"
    role = "Identifies the technology stack that public evidence supports, plus operational activity and infrastructure or integration needs."
    allowed_tools = {"website", "job_search"}
    categories = ("technology", "operational_activity", "infrastructure_requirement", "integration")
    llm_task = ("Describe operational activity and possible infrastructure or workflow requirements that the evidence supports, "
                "and whether any of the seller's products could address them. Never claim the company uses a technology "
                "that is not named in the evidence.")

    async def gather(self, ctx: AgentContext, tb, store: EvidenceStore) -> None:
        if ctx.domain:
            store.add_all(await tb.website.collect(ctx.domain))
        else:
            tb.website.notes.append("No website is on record for this customer, so site technology could not be detected.")
        store.add_all(await tb.jobs.collect(ctx.customer.company_name))

    def _technologies(self, store: EvidenceStore) -> dict[str, dict]:
        """name -> {category, via, evidence: [Evidence]}. Only technologies with a concrete marker or mention."""
        techs: dict[str, dict] = {}
        for ev in store.of_kind("tech_fingerprint"):
            name = ev.meta["technology"]
            techs.setdefault(name, {"category": ev.meta.get("category", ""), "via": "site_fingerprint", "evidence": []})["evidence"].append(ev)
        for ev in store.of_kind("website_page", "job_posting"):
            names = ev.meta.get("tech_mentions") or [n for n, _ in find_tech_mentions(f"{ev.title} {ev.excerpt}")] if ev.kind == "job_posting" else ev.meta.get("tech_mentions", [])
            for n in names:
                t = techs.setdefault(n, {"category": TERM_CATEGORY.get(n, ""), "via": "hiring_text", "evidence": []})
                if ev not in t["evidence"]:
                    t["evidence"].append(ev)
        return techs

    def extract(self, ctx, store: EvidenceStore, fid):
        out = []
        techs = self._technologies(store)
        for name, t in techs.items():
            if t["via"] == "site_fingerprint":
                out.append(make_finding(
                    fid=fid(), agent=self.name, category="technology", title=f"Technology in use: {name}",
                    description=f"{t['evidence'][0].excerpt} This indicates the site uses {name}; it does not describe the wider stack.",
                    evs=t["evidence"][:2], basis="heuristic", now=ctx.now))
            else:
                out.append(make_finding(
                    fid=fid(), agent=self.name, category="technology", title=f"Technology mentioned in hiring content: {name}",
                    description=f"{name} ({t['category']}) is named in careers or job-posting text, which suggests the company uses or is hiring for it. Exact deployment is unknown.",
                    evs=t["evidence"][:3], basis="heuristic", now=ctx.now, confidence="medium"))
        supported = {}
        for p in ctx.company.products:
            for integ in p.integrations:
                supported.setdefault(_canon(integ), []).append((p.name, integ))
        for name, t in techs.items():
            for pname, integ in supported.get(_canon(name), []):
                out.append(make_finding(
                    fid=fid(), agent=self.name, category="integration", title=f"{name} detected; {pname} supports {integ}",
                    description=f"Evidence points to {name} at this company, and {pname} lists a {integ} integration.",
                    evs=t["evidence"][:2], basis="heuristic", now=ctx.now, confidence="medium",
                    relevance=f"{pname} integrates with {integ} (a signal, not a confirmed requirement)."))
        return out

    def extras(self, ctx, store, findings):
        techs = []
        by_title = {f.title.split(": ", 1)[-1]: f for f in findings if f.category == "technology" and f.basis == "heuristic"}
        for name, t in self._technologies(store).items():
            f = by_title.get(name)
            techs.append({"name": name, "category": t["category"], "via": t["via"],
                          "confidence": f.confidence if f else "low", "evidence_ids": [e.id for e in t["evidence"]],
                          "finding_id": f.id if f else None})
        return {"technologies": techs}

    def summarize(self, findings, store):
        n = len([f for f in findings if f.category == "technology"])
        return f"{n} technology finding(s) supported by evidence." if findings else "No technology evidence was found."
