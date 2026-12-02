import re

from app.research.agents.base import AgentContext, BaseAgent, EvidenceStore, make_finding
from app.research.agents.facts import product_link

CLASSES = [
    ("acquisition", re.compile(r"\bacqui(?:res|red|sition)\b|\bmerg(?:er|es|ed)\b|\btakeover\b", re.I)),
    ("funding", re.compile(r"\braises?\b|\bfunding\b|\bseries [a-f]\b|\binvestment\b|\bvaluation\b", re.I)),
    ("leadership_change", re.compile(r"\bappoints?\b|\bnames?\b.*\b(?:ceo|cfo|cto|chief|head)\b|\bsteps down\b|\bjoins as\b|\bchief [a-z]+ officer\b", re.I)),
    ("partnership", re.compile(r"\bpartner(?:s|ship|ed)?\b|\bcollaborat|\balliance\b|\bteams? up\b", re.I)),
    ("product_launch", re.compile(r"\blaunch(?:es|ed)?\b|\bunveils?\b|\bintroduces?\b|\breleases?\b", re.I)),
    ("expansion", re.compile(r"\bexpan(?:ds|sion|ding)\b|\bopens?\b|\bnew (?:office|hub|market|facility|storefront)\b", re.I)),
    ("public_statement", re.compile(r"\bannounces?\b|\bsaid\b|\bstatement\b|\bsays\b", re.I)),
]


class NewsAgent(BaseAgent):
    name = "news_developments"
    id_prefix = "N"
    role = "Finds recent company news: funding, acquisitions, partnerships, launches, leadership changes, expansion and public statements."
    allowed_tools = {"news_search"}
    categories = ("funding", "acquisition", "partnership", "product_launch", "leadership_change", "expansion", "public_statement")
    llm_task = ("Summarise what each news item may mean for the company's priorities. Prefer recent items. "
                "Do not combine different items into one claim.")

    async def gather(self, ctx: AgentContext, tb, store: EvidenceStore) -> None:
        store.add_all(await tb.news.collect(ctx.customer.company_name))

    def extract(self, ctx, store: EvidenceStore, fid):
        out = []
        items = sorted(store.of_kind("news_article"), key=lambda e: e.published_date or "", reverse=True)
        for ev in items:
            text = f"{ev.title} {ev.excerpt}"
            category = next((c for c, rx in CLASSES if rx.search(text)), None)
            if category is None:
                continue
            old = ev.meta.get("age_days") is not None and ev.meta["age_days"] > 730
            note = " (older than two years)" if old else " (undated)" if ev.meta.get("undated") else ""
            out.append(make_finding(fid=fid(), agent=self.name, category=category, title=ev.title + note, description=ev.excerpt[:400],
                                    evs=[ev], basis="reported", now=ctx.now, relevance=product_link(text, ctx.company)))
        return out

    def summarize(self, findings, store):
        if not store.items:
            return "No recent news was found."
        cats = sorted({f.category for f in findings})
        return f"{len(findings)} news finding(s): {', '.join(cats) or 'none classified'}."
