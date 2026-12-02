"""Free company enrichment (no API key needed). Two sources, both replaceable behind one interface:
  - WebsiteEnricher: the customer's own homepage (meta description). Highest priority.
  - WikipediaEnricher: the Wikipedia summary, only when the article clearly matches the company name.
CompositeEnricher merges them: the first source to fill a field wins. Nothing is guessed."""
import re
from dataclasses import dataclass, field
from urllib.parse import quote

import httpx

from app.research.tools.base import ToolError
from app.research.tools.collectors import core_name, parse_html
from app.research.tools.fetcher import SafeFetcher
from app.utils.time import iso, utcnow

USER_AGENT = "SalesIntelligenceBot/1.0 (company research)"
GENERIC = {"inc", "ltd", "llc", "limited", "group", "systems", "company", "co", "corp", "corporation", "technologies",
           "technology", "holdings", "the", "and", "pvt", "private", "plc", "gmbh", "sa", "ag"}


@dataclass
class EnrichmentResult:
    fields: dict = field(default_factory=dict)
    sources: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    errors: list = field(default_factory=list)


def _sig(name: str) -> set[str]:
    return {t for t in re.sub(r"[^a-z0-9]+", " ", name.lower()).split() if t not in GENERIC and len(t) > 1}


def title_matches(company: str, title: str) -> bool:
    want, have = _sig(core_name(company)), _sig(title)
    return bool(want) and want <= have


class WebsiteEnricher:
    provider = "website"

    def __init__(self, fetcher=None, timeout: float = 8.0, transport=None):
        self.fetcher = fetcher
        self.timeout, self.transport = timeout, transport

    async def enrich(self, company_name: str, domain: str | None) -> EnrichmentResult:
        res = EnrichmentResult()
        if not domain:
            res.notes.append("No website domain on record, so the website was not read.")
            return res
        fetcher = self.fetcher or SafeFetcher(timeout=self.timeout, min_interval=0, transport=self.transport)
        try:
            page = await fetcher.fetch(f"https://{domain}/")
        except ToolError as exc:
            res.errors.append(f"Website could not be read: {exc}")
            return res
        parsed = parse_html(page.html)
        desc = (parsed.meta.get("description") or parsed.meta.get("og:description") or "").strip()
        if desc:
            res.fields["description"] = desc[:700]
            res.sources.append({"name": domain, "url": page.final_url, "retrieved_at": iso(utcnow())})
        else:
            res.notes.append("The website has no meta description.")
        return res


class WikipediaEnricher:
    provider = "wikipedia"

    def __init__(self, transport=None, timeout: float = 8.0):
        self.transport, self.timeout = transport, timeout

    async def enrich(self, company_name: str, domain: str | None) -> EnrichmentResult:
        res = EnrichmentResult()
        name = core_name(company_name)
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport,
                                         headers={"User-Agent": USER_AGENT}) as client:
                r = await client.get("https://en.wikipedia.org/w/api.php", params={
                    "action": "opensearch", "search": name, "limit": "5", "namespace": "0", "format": "json"})
                r.raise_for_status()
                data = r.json()
                titles, urls = data[1], data[3]
                match = next(((t, u) for t, u in zip(titles, urls) if title_matches(name, t)), None)
                if match is None:
                    res.notes.append(f"Wikipedia: no article clearly about '{name}'.")
                    return res
                title, url = match
                s = await client.get("https://en.wikipedia.org/api/rest_v1/page/summary/" + quote(title.replace(" ", "_")))
                s.raise_for_status()
                summary = s.json()
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
            res.errors.append(f"Wikipedia could not be used ({type(exc).__name__}).")
            return res
        if summary.get("type") == "disambiguation" or not summary.get("extract"):
            res.notes.append("Wikipedia: the match is a disambiguation page or has no summary.")
            return res
        res.fields["description"] = summary["extract"][:700]
        page_url = ((summary.get("content_urls") or {}).get("desktop") or {}).get("page") or url
        res.sources.append({"name": "Wikipedia", "url": page_url, "retrieved_at": iso(utcnow())})
        return res


class CompositeEnricher:
    provider = "website+wikipedia"

    def __init__(self, *providers):
        self.providers = providers

    async def enrich(self, company_name: str, domain: str | None) -> EnrichmentResult:
        merged = EnrichmentResult()
        for p in self.providers:
            r = await p.enrich(company_name, domain)
            for k, v in r.fields.items():
                merged.fields.setdefault(k, v)
            merged.sources += r.sources
            merged.notes += r.notes
            merged.errors += r.errors
        return merged


def get_enrichment_provider() -> CompositeEnricher:
    return CompositeEnricher(WebsiteEnricher(), WikipediaEnricher())
