"""Search provider(s). Tavily is the live implementation; the Protocol in base.py lets another
provider be dropped in via configuration without touching agents."""
import asyncio
from urllib.parse import urlsplit

import httpx

from app.research.tools.base import RateLimiter, SearchHit, ToolError, sanitize_text


class SearchError(ToolError):
    pass


async def request_json(method: str, url: str, *, headers: dict, json: dict | None, timeout: float,
                       retries: int = 2, transport: httpx.AsyncBaseTransport | None = None) -> dict:
    """HTTP with timeout and retries (timeouts, 429, 5xx). 4xx other than 429 are not retried."""
    last: Exception | None = None
    async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
        for attempt in range(retries + 1):
            try:
                r = await client.request(method, url, headers=headers, json=json)
                if r.status_code == 429 or r.status_code >= 500:
                    last = SearchError(f"Search provider returned HTTP {r.status_code}")
                elif r.status_code >= 400:
                    raise SearchError(f"Search request rejected (HTTP {r.status_code})")
                else:
                    return r.json()
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last = SearchError(f"Search request failed: {type(exc).__name__}")
            except ValueError:
                raise SearchError("Search provider returned invalid JSON")
            if attempt < retries:
                await asyncio.sleep(0.8 * (attempt + 1))
    raise last or SearchError("Search request failed")


class TavilySearch:
    provider = "tavily"
    simulated = False
    URL = "https://api.tavily.com/search"

    def __init__(self, api_key: str, timeout: float = 12.0, min_interval: float = 0.3,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.api_key, self.timeout, self._transport = api_key, timeout, transport
        self._limiter = RateLimiter(min_interval)

    async def search(self, query: str, *, max_results: int = 5, news: bool = False, days: int | None = None) -> list[SearchHit]:
        await self._limiter.wait("tavily")
        payload = {"query": query, "max_results": max_results, "search_depth": "basic",
                   "topic": "news" if news else "general", "include_answer": False}
        if news and days:
            payload["days"] = days
        data = await request_json("POST", self.URL, headers={"Authorization": f"Bearer {self.api_key}"},
                                  json=payload, timeout=self.timeout, transport=self._transport)
        hits = []
        for r in data.get("results", []) or []:
            url = r.get("url")
            if not url:
                continue
            date = (r.get("published_date") or "")[:10] or None
            hits.append(SearchHit(
                title=sanitize_text(r.get("title"), 200), url=url, snippet=sanitize_text(r.get("content"), 900),
                published_date=date, source_name=(urlsplit(url).hostname or "").removeprefix("www.")))
        return hits
