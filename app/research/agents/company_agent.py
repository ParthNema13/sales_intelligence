import re

from app.research.agents.base import AgentContext, BaseAgent, EvidenceStore, make_finding
from app.research.agents.facts import extract_facts, product_link
from app.research.tools.collectors import core_name

CATEGORY_HINTS = [("history", re.compile(r"founded|established|headquarter|history|began|since \d{4}", re.I)),
                  ("market_position", re.compile(r"leading|largest|market|competitor|customers include|trusted by", re.I))]


class CompanyIntelligenceAgent(BaseAgent):
    name = "company_intelligence"
    id_prefix = "C"
    role = "Researches the company's history, business model, offerings, market position and business segments."
    allowed_tools = {"website", "web_search"}
    categories = ("history", "business_model", "offering", "market_position", "segment")
    llm_task = ("Describe the company's history, business model, main products or services, market position and "
                "business segments. One finding per topic; only topics the evidence actually covers.")

    async def gather(self, ctx: AgentContext, tb, store: EvidenceStore) -> None:
        if ctx.domain:
            store.add_all(await tb.website.collect(ctx.domain, focus="about"))
        else:
            tb.website.notes.append("No website is on record for this customer, so its own site was not read.")
        store.add_all(await tb.search.collect(f'"{core_name(ctx.customer.company_name)}" company overview history headquarters', max_results=4))

    def extract(self, ctx, store: EvidenceStore, fid):
        out = []
        for ev in store.of_kind("website_page", "search_result"):
            text = ev.meta.get("description") or ev.excerpt
            if ev.kind == "website_page":
                role = ev.meta.get("role")
                category = "history" if role == "about" else "offering"
                title = f"Company website ({role}): {ev.title}"
            else:
                category = next((c for c, rx in CATEGORY_HINTS if rx.search(ev.excerpt)), "offering")
                title = f"Web result: {ev.title}"
            facts = extract_facts(ev.excerpt)
            out.append(make_finding(fid=fid(), agent=self.name, category=category, title=title, description=text[:400],
                                    evs=[ev], basis="reported", now=ctx.now, relevance=product_link(ev.excerpt, ctx.company), facts=facts))
        return out

    def summarize(self, findings, store):
        if not findings:
            return "No company information could be retrieved."
        first_party = sum(1 for e in store.items if e.first_party)
        return f"{len(findings)} finding(s) ({first_party} from the company's own website)."
