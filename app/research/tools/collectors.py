"""The four research tools agents can be granted. They retrieve and normalise; they never interpret.

  website      - the customer's own site (home, about, careers, products) + technology fingerprints
  web_search   - general web search
  news_search  - recent news about the company
  job_search   - hiring information (see JobListingsTool for its limits)
"""
import asyncio
import re
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from app.research.tools.base import (
    RunState, SearchHit, ToolBudgetExceeded, ToolDoc, ToolError, ToolRecorder, ToolSet, sanitize_text,
)
from app.research.tools.techdetect import detect_from_page, find_tech_mentions

ROLE_WORDS = re.compile(
    r"\b(engineer|developer|analyst|manager|director|scientist|designer|specialist|executive|representative|"
    r"coordinator|architect|lead|head of|vp|vice president|chief|officer|accountant|consultant|administrator|"
    r"technician|associate|intern|planner|supervisor|operator|recruiter)\b", re.I)


def core_name(name: str) -> str:
    """'Atlas Freight Systems (sample)' -> 'Atlas Freight Systems'."""
    return re.sub(r"\s*\(.*?\)\s*", " ", name).strip()


class _PageParser(HTMLParser):
    BLOCK = {"p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "div", "tr", "td", "section", "article", "br", "a", "span", "button"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title, self.meta, self.chunks = "", {}, []
        self.anchors: list[tuple[str, str]] = []
        self._skip, self._in_title, self._href, self._atext, self._buf = 0, False, None, [], []

    def _flush(self):
        text = " ".join("".join(self._buf).split())
        if text:
            self.chunks.append(text)
        self._buf = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
        elif tag == "meta":
            key = (a.get("name") or a.get("property") or "").lower()
            if key and a.get("content"):
                self.meta[key] = a["content"]
        elif tag in ("script", "style", "noscript"):
            self._skip += 1
        elif tag == "a" and a.get("href"):
            self._href, self._atext = a["href"], []
        if tag in self.BLOCK and not self._skip:
            self._flush()

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag in ("script", "style", "noscript"):
            self._skip = max(0, self._skip - 1)
        elif tag == "a" and self._href is not None:
            self.anchors.append((self._href, " ".join("".join(self._atext).split())))
            self._href = None
        if tag in self.BLOCK and not self._skip:
            self._flush()

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self._buf.append(data)
            if self._href is not None:
                self._atext.append(data)

    def close(self):
        super().close()
        self._flush()


def parse_html(html: str) -> _PageParser:
    p = _PageParser()
    try:
        p.feed(html)
        p.close()
    except Exception:  # malformed HTML must never break research
        pass
    return p


class _Collector:
    name = ""

    def __init__(self, toolset: ToolSet, state: RunState, recorder: ToolRecorder):
        self._ts, self._state, self._rec = toolset, state, recorder
        self.notes: list[str] = []

    async def _search(self, query: str, *, news: bool = False, days: int | None = None, max_results: int = 5) -> list[SearchHit]:
        if self._ts.search is None:
            self.notes.append("Web search is not configured (set SEARCH_PROVIDER and SEARCH_API_KEY), so search-based evidence is missing.")
            self._rec.record(self.name, query, False, error="web search not configured")
            return []
        key = (query, news, days, max_results)

        async def go():
            self._state.budget.consume("search")
            return await self._ts.search.search(query, max_results=max_results, news=news, days=days)

        # In-flight sharing: agents run in parallel, so a second agent asking the same thing awaits the
        # first agent's request instead of repeating it (and spending shared budget twice).
        task = self._state.searches.get(key)
        if task is None:
            task = self._state.searches[key] = asyncio.ensure_future(go())
        try:
            hits = await asyncio.shield(task)
            self._rec.record(self.name, query, True, len(hits), simulated=self._ts.search.simulated)
            return hits
        except ToolBudgetExceeded as exc:
            self.notes.append(str(exc))
            self._rec.record(self.name, query, False, error=str(exc))
        except ToolError as exc:
            self.notes.append(f"Search failed for '{sanitize_text(query, 60)}': {exc}")
            self._rec.record(self.name, query, False, error=str(exc))
        return []

    async def _fetch(self, url: str, optional: bool = False):
        if self._ts.fetcher is None:
            self.notes.append("Website analysis is disabled, so the customer's own site was not read.")
            self._rec.record(self.name, url, False, error="website fetching disabled")
            return None

        async def go():
            self._state.budget.consume("fetch")
            return await self._ts.fetcher.fetch(url)

        task = self._state.pages.get(url)
        if task is None:
            task = self._state.pages[url] = asyncio.ensure_future(go())
        try:
            page = await asyncio.shield(task)
            self._rec.record(self.name, url, True, 1, simulated=getattr(page, "simulated", False))
            return page
        except ToolBudgetExceeded as exc:
            self.notes.append(str(exc))
            self._rec.record(self.name, url, False, error=str(exc), optional=optional)
        except ToolError as exc:
            p = urlsplit(url)
            if not optional:
                self.notes.append(f"Could not read {p.netloc}{p.path}: {exc}")
            self._rec.record(self.name, url, False, error=str(exc), optional=optional)
        return None


class WebSearchTool(_Collector):
    name = "web_search"

    async def collect(self, query: str, *, max_results: int = 5) -> list[ToolDoc]:
        hits = await self._search(query, max_results=max_results)
        return [ToolDoc(tool=self.name, kind="search_result", title=h.title, url=h.url, source_name=h.source_name,
                        published_date=h.published_date, excerpt=sanitize_text(h.snippet, 900), simulated=h.simulated)
                for h in hits]


class NewsTool(_Collector):
    name = "news_search"

    async def collect(self, company: str, *, days: int = 540, max_results: int = 6) -> list[ToolDoc]:
        core = core_name(company)
        queries = [f'"{core}" funding OR acquisition OR partnership OR launch OR appoints OR expansion',
                   f'"{core}" announces']
        docs: dict[str, ToolDoc] = {}
        for q in queries:
            for h in await self._search(q, news=True, days=days, max_results=max_results):
                text = f"{h.title} {h.snippet}".lower()
                if core.lower() not in text or h.url in docs:  # drop results that don't mention the company
                    continue
                age = None
                if h.published_date:
                    try:
                        age = (self._state.now.date() - date.fromisoformat(h.published_date)).days
                    except ValueError:
                        pass
                docs[h.url] = ToolDoc(tool=self.name, kind="news_article", title=h.title, url=h.url,
                                      source_name=h.source_name, published_date=h.published_date,
                                      excerpt=sanitize_text(h.snippet, 900), simulated=h.simulated,
                                      meta={"age_days": age, "undated": h.published_date is None})
        return list(docs.values())


class JobListingsTool(_Collector):
    """Hiring evidence found via web search (careers pages, job boards' public snippets).

    Limit, stated honestly: this is NOT a job-board API. It sees what search snippets and public careers
    pages reveal, so counts are lower bounds and never exhaustive.
    """
    name = "job_search"
    JOBISH = re.compile(r"\b(hiring|careers?|jobs?|job openings?|open positions?|apply now|vacanc)", re.I)

    @staticmethod
    def _titles(text: str, core: str) -> list[str]:
        """Role titles from a snippet: drop the company name and boilerplate, split on separators, keep short title-like parts."""
        cleaned = re.sub(re.escape(core), " ", text, flags=re.I)
        cleaned = re.sub(r"\b(is|are)\s+hiring\b:?|\bhiring\b:?|\bcareers( at)?\b|\bjobs?\b|\bincluding\b|\broles? in\b", ";", cleaned, flags=re.I)
        cleaned = re.sub(r"\d+\+?\s+(?:open\s+)?(?:jobs|positions|roles|openings|vacancies)", ";", cleaned, flags=re.I)
        parts = [p.strip(" .,:-–") for p in re.split(r"[|\n;•·]| - | – | and ", cleaned)]
        return [p for p in parts if 4 < len(p) <= 60 and len(p.split()) <= 8 and ROLE_WORDS.search(p)]

    async def collect(self, company: str, *, max_results: int = 6) -> list[ToolDoc]:
        core = core_name(company)
        docs: dict[str, ToolDoc] = {}
        for q in (f'"{core}" careers open positions hiring', f'"{core}" jobs hiring engineer analyst manager'):
            for h in await self._search(q, max_results=max_results):
                text = f"{h.title} {h.snippet}"
                if core.lower() not in text.lower() or not self.JOBISH.search(text + " " + h.url) or h.url in docs:
                    continue
                titles = self._titles(text, core)
                claimed = re.search(r"(\d{1,4})\+?\s+(?:open\s+)?(?:jobs|positions|roles|openings|vacancies)", text, re.I)
                docs[h.url] = ToolDoc(tool=self.name, kind="job_posting", title=h.title, url=h.url, source_name=h.source_name,
                                      published_date=h.published_date, excerpt=sanitize_text(h.snippet, 900), simulated=h.simulated,
                                      meta={"job_titles": [t.strip() for t in titles][:20],
                                            "open_roles_claimed": int(claimed.group(1)) if claimed else None})
        return list(docs.values())


class WebsiteTool(_Collector):
    name = "website"
    # Only used when the homepage exposes no usable links; every guess costs shared fetch budget.
    FALLBACK_PATHS = ["/about", "/careers", "/products"]
    ROLE_PATTERNS = {"careers": re.compile(r"career|jobs|join-us|work-with-us|openings", re.I),
                     "about": re.compile(r"about|company|who-we-are|our-story", re.I),
                     "products": re.compile(r"product|solution|services|platform|what-we-do", re.I)}

    def _role(self, path: str) -> str:
        for role, rx in self.ROLE_PATTERNS.items():
            if rx.search(path):
                return role
        return "other"

    async def collect(self, domain: str, *, focus: str | None = None, max_pages: int = 5) -> list[ToolDoc]:
        host = re.sub(r"^https?://", "", domain.strip()).split("/")[0].lower()
        if not host:
            return []
        base = f"https://{host}/"
        home = await self._fetch(base)
        if home is None:  # https failed: try plain http once
            base = f"http://{host}/"
            home = await self._fetch(base)
            if home is None:
                return []

        pages = [(base, home)]
        parsed_home = parse_html(home.html)
        discovered: list[str] = []
        for href, _ in parsed_home.anchors:
            absolute = urljoin(home.final_url, href.split("#")[0])
            p = urlsplit(absolute)
            if p.netloc.lower().removeprefix("www.") == host.removeprefix("www.") and self._role(p.path) != "other":
                discovered.append(absolute)
        candidates = list(dict.fromkeys(discovered)) or [urljoin(base, p) for p in self.FALLBACK_PATHS]
        if focus:
            candidates.sort(key=lambda u: 0 if self._role(urlsplit(u).path) == focus else 1)
        for url in candidates:
            if len(pages) >= max_pages or url.rstrip("/") == base.rstrip("/"):
                continue
            page = await self._fetch(url, optional=True)
            if page is not None:
                pages.append((url, page))

        docs: list[ToolDoc] = []
        for url, page in pages:
            parsed = parsed_home if url == base else parse_html(page.html)
            role = "home" if url == base else self._role(urlsplit(page.final_url).path)
            desc = parsed.meta.get("description") or parsed.meta.get("og:description") or ""
            body = " ".join(parsed.chunks)
            titles = list(dict.fromkeys(c for c in parsed.chunks if 4 < len(c) <= 80 and ROLE_WORDS.search(c)))[:60] if role == "careers" else []
            mentions = [n for n, _ in find_tech_mentions(body)] if role in ("careers", "other", "products") else []
            docs.append(ToolDoc(
                tool=self.name, kind="website_page", title=sanitize_text(parsed.title, 160) or page.final_url,
                url=page.final_url, source_name=host.removeprefix("www."), excerpt=sanitize_text(f"{desc} {body}", 1500),
                first_party=True, simulated=page.simulated,
                meta={"role": role, "description": sanitize_text(desc, 400), "job_titles": titles, "tech_mentions": mentions}))

        for hit in detect_from_page(home.html, home.headers):
            docs.append(ToolDoc(
                tool=self.name, kind="tech_fingerprint", title=f"Technology detected: {hit.name}", url=home.final_url,
                source_name=host.removeprefix("www."), excerpt=sanitize_text(f"{hit.name} ({hit.category}): {hit.marker}", 300),
                first_party=True, simulated=home.simulated, meta={"technology": hit.name, "category": hit.category}))
        return docs
