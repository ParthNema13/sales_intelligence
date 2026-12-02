"""Builds the ToolSet from configuration and states plainly what is (not) available."""
from app.config import get_settings
from app.research.tools.base import ToolSet
from app.research.tools.fetcher import SafeFetcher
from app.research.tools.search import TavilySearch
from app.research.tools.simulated import SimulatedFetcher, SimulatedSearch


def build_toolset() -> ToolSet:
    s = get_settings()
    provider = s.search_provider.strip().lower()
    if provider == "simulated":
        return ToolSet(SimulatedSearch(), SimulatedFetcher(), "simulated", "simulated", notes=[
            "SIMULATED research mode (SEARCH_PROVIDER=simulated): all search and website data is fictional "
            "development data, not real research."])

    notes: list[str] = []
    fetcher = SafeFetcher(timeout=s.research_http_timeout_seconds, min_interval=s.website_min_interval_seconds) \
        if s.website_fetch_enabled else None
    search = None
    if provider == "tavily":
        if s.search_api_key:
            search = TavilySearch(s.search_api_key, timeout=s.research_http_timeout_seconds)
        else:
            notes.append("SEARCH_PROVIDER=tavily is set but SEARCH_API_KEY is empty.")
    elif provider:
        notes.append(f"Unknown SEARCH_PROVIDER '{provider}' (supported: tavily, simulated).")
    if search is None:
        notes.append("No live search provider is configured: news, hiring and web-search evidence are unavailable. "
                     "Only the customer's own website is analysed.")
    if fetcher is None:
        notes.append("Website analysis is disabled (WEBSITE_FETCH_ENABLED=false).")

    mode = "live" if (search and fetcher) else "limited" if (search or fetcher) else "none"
    return ToolSet(search, fetcher, mode, provider or "none", notes=notes)


def get_research_tools() -> ToolSet:
    """FastAPI dependency (overridable in tests)."""
    return build_toolset()
