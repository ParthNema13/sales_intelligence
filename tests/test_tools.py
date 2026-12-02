import httpx
import pytest

from app.research.tools.base import (
    RunState, ToolBudget, ToolNotAllowed, ToolRecorder, ToolSet, sanitize_text,
)
from app.research.tools.fetcher import FetchBlocked, FetchError, SafeFetcher
from app.research.tools.search import SearchError, TavilySearch
from app.research.tools.simulated import COMPANIES, SimulatedFetcher, SimulatedSearch
from app.research.tools.techdetect import detect_from_page, find_tech_mentions
from tests.conftest import NOW, FakeFetcher, FakeSearch, hit, toolset

PUBLIC = "93.184.216.34"


def fetcher(handler, resolver_ips=(PUBLIC,), **kw):
    async def resolver(host, port):
        return list(resolver_ips)
    return SafeFetcher(resolver=resolver, transport=httpx.MockTransport(handler), min_interval=0, **kw)


def html_ok(request):
    if request.url.path == "/robots.txt":
        return httpx.Response(404)
    return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8", "server": "cloudflare"}, text="<title>Hi</title>")


# ---------- SSRF-safe fetcher ----------
async def test_fetch_pins_connection_to_validated_ip():
    seen = []
    def handler(req):
        seen.append(req)
        return html_ok(req)
    page = await fetcher(handler).fetch("https://example.com/about")
    assert page.status == 200 and "<title>Hi" in page.html
    page_req = [r for r in seen if r.url.path == "/about"][0]
    assert page_req.url.host == PUBLIC and page_req.headers["host"] == "example.com"  # connects to the checked IP
    assert page_req.extensions.get("sni_hostname") == "example.com"


@pytest.mark.parametrize("url", ["ftp://example.com/", "http://example.com:8080/", "http://user:pw@example.com/", "file:///etc/passwd", "http:///nohost"])
async def test_fetch_rejects_bad_urls(url):
    with pytest.raises(FetchBlocked):
        await fetcher(html_ok).fetch(url)


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.5", "192.168.1.9", "169.254.169.254", "172.16.0.1", "::1", "0.0.0.0", "100.64.0.1"])
async def test_fetch_never_contacts_non_public_addresses(ip):
    called = []
    f = fetcher(lambda r: called.append(r) or html_ok(r), resolver_ips=(ip,))
    with pytest.raises(FetchBlocked):
        await f.fetch("https://internal.example.com/")
    assert called == []


async def test_fetch_blocks_if_any_resolved_address_is_private():
    with pytest.raises(FetchBlocked):
        await fetcher(html_ok, resolver_ips=(PUBLIC, "10.1.1.1")).fetch("https://mixed.example.com/")


async def test_redirect_to_private_host_is_blocked():
    async def resolver(host, port):
        return ["10.0.0.9"] if host == "internal.corp" else [PUBLIC]
    def handler(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(302, headers={"location": "http://internal.corp/admin"})
    f = SafeFetcher(resolver=resolver, transport=httpx.MockTransport(handler), min_interval=0)
    with pytest.raises(FetchBlocked):
        await f.fetch("https://example.com/")


async def test_redirect_limit_and_relative_redirects():
    def loop(req):
        return httpx.Response(404) if req.url.path == "/robots.txt" else httpx.Response(302, headers={"location": "/again"})
    with pytest.raises(FetchError, match="redirects"):
        await fetcher(loop).fetch("https://example.com/")
    def one(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if req.url.path == "/old":
            return httpx.Response(301, headers={"location": "/new"})
        return html_ok(req)
    assert (await fetcher(one).fetch("https://example.com/old")).final_url == "https://example.com/new"


async def test_non_html_error_status_and_size_cap():
    def handler(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if req.url.path == "/pdf":
            return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF")
        if req.url.path == "/missing":
            return httpx.Response(404)
        return httpx.Response(200, headers={"content-type": "text/html"}, content=b"a" * 5000)
    f = fetcher(handler, max_bytes=1000)
    with pytest.raises(FetchError, match="Not an HTML"):
        await f.fetch("https://example.com/pdf")
    with pytest.raises(FetchError, match="404"):
        await f.fetch("https://example.com/missing")
    big = await f.fetch("https://example.com/big")
    assert big.truncated and len(big.html) == 1000


async def test_robots_txt_is_honoured():
    def handler(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(200, headers={"content-type": "text/plain"}, text="User-agent: *\nDisallow: /private\n")
        return html_ok(req)
    f = fetcher(handler)
    assert (await f.fetch("https://example.com/public")).status == 200
    with pytest.raises(FetchBlocked, match="robots"):
        await f.fetch("https://example.com/private/page")


async def test_dns_failure_is_a_clean_error():
    async def resolver(host, port):
        raise OSError("nxdomain")
    with pytest.raises(FetchError, match="resolve"):
        await SafeFetcher(resolver=resolver, min_interval=0).fetch("https://nope.example.com/")


# ---------- search provider ----------
def tavily(handler, **kw):
    return TavilySearch("key-123", min_interval=0, transport=httpx.MockTransport(handler), **kw)


async def test_tavily_request_shape_and_parsing():
    seen = {}
    def handler(req):
        import json
        seen["body"], seen["auth"] = json.loads(req.content), req.headers["authorization"]
        return httpx.Response(200, json={"results": [
            {"title": "Acme raises Series B", "url": "https://www.techpress.com/acme", "content": "Acme raised funds.\x00", "published_date": "2026-10-01T09:00:00Z"},
            {"title": "no url", "content": "skipped"}]})
    hits = await tavily(handler).search("acme funding", news=True, days=90, max_results=3)
    assert seen["auth"] == "Bearer key-123"
    assert seen["body"]["topic"] == "news" and seen["body"]["days"] == 90 and seen["body"]["max_results"] == 3
    assert len(hits) == 1 and hits[0].published_date == "2026-10-01" and hits[0].source_name == "techpress.com"
    assert "\x00" not in hits[0].snippet


async def test_tavily_retries_server_errors_but_not_client_errors(monkeypatch):
    async def fast(_):
        return None
    monkeypatch.setattr("app.research.tools.search.asyncio.sleep", fast)
    calls = {"n": 0}
    def flaky(req):
        calls["n"] += 1
        return httpx.Response(500) if calls["n"] < 3 else httpx.Response(200, json={"results": []})
    assert await tavily(flaky).search("q") == [] and calls["n"] == 3
    calls["n"] = 0
    def rejected(req):
        calls["n"] += 1
        return httpx.Response(401)
    with pytest.raises(SearchError, match="rejected"):
        await tavily(rejected).search("q")
    assert calls["n"] == 1  # 4xx is not retried
    with pytest.raises(SearchError):
        await tavily(lambda r: httpx.Response(200, content=b"<html>")).search("q")
    calls["n"] = 0
    def always_429(req):
        calls["n"] += 1
        return httpx.Response(429)
    with pytest.raises(SearchError):
        await tavily(always_429).search("q")
    assert calls["n"] == 3


# ---------- detection ----------
def test_fingerprints_need_a_real_marker():
    hits = {h.name for h in detect_from_page('<script src="https://cdn.shopify.com/x.js"></script>', {"server": "cloudflare"})}
    assert hits == {"Shopify", "Cloudflare"}
    assert detect_from_page("<html>We love Shopify and WordPress</html>", {}) == []  # a name in text is not a marker


def test_tech_mentions_use_word_boundaries():
    found = dict(find_tech_mentions("Experience with Snowflake, Kafka and Postgres. JavaScript is a plus. We use AWS."))
    assert {"Snowflake", "Kafka", "PostgreSQL", "AWS"} <= set(found) and "Java" not in found


def test_sanitize_strips_control_characters_and_caps_length():
    assert sanitize_text("a\x00b\x07 c\n\n d", 50) == "a b c d" and len(sanitize_text("x" * 999, 10)) == 10


# ---------- collectors ----------
HOME = '<html><head><title>Acme</title><meta name="description" content="Acme sells things"></head><body><a href="/careers">Jobs</a><a href="/about">About</a>Welcome</body></html>'
CAREERS = "<html><title>Careers</title><body><ul><li>Senior Data Engineer</li><li>Marketing Manager</li><li>Sales Executive</li></ul><p>We use Snowflake daily.</p></body></html>"


def state(budget=(5, 5)):
    return RunState(ToolBudget(*budget), NOW)


async def test_website_tool_collects_pages_titles_and_fingerprints():
    f = FakeFetcher({"acme.com": HOME + '<script src="https://cdn.shopify.com/a.js"></script>', "acme.com/careers": CAREERS})
    tb = toolset(None, f).for_agent("a", {"website"}, state(), ToolRecorder())
    docs = await tb.website.collect("https://acme.com/")
    roles = {d.meta.get("role") for d in docs if d.kind == "website_page"}
    assert {"home", "careers"} <= roles
    careers = next(d for d in docs if d.meta.get("role") == "careers")
    assert "Senior Data Engineer" in careers.meta["job_titles"] and "Snowflake" in careers.meta["tech_mentions"]
    assert all(d.first_party for d in docs) and any(d.meta.get("technology") == "Shopify" for d in docs)


async def test_missing_optional_pages_are_not_failures_but_missing_home_is():
    rec = ToolRecorder()
    tb = toolset(None, FakeFetcher({"acme.com": HOME})).for_agent("a", {"website"}, state(), rec)
    await tb.website.collect("acme.com")
    assert any(u.optional and not u.ok for u in rec.uses) and tb.limitations() == []
    rec2 = ToolRecorder()
    tb2 = toolset(None, FakeFetcher({})).for_agent("a", {"website"}, state(), rec2)
    assert await tb2.website.collect("acme.com") == [] and tb2.limitations()


async def test_page_cache_prevents_duplicate_fetches_across_agents():
    f = FakeFetcher({"acme.com": HOME, "acme.com/careers": CAREERS})
    st, ts = state((5, 20)), None
    ts = toolset(None, f)
    await ts.for_agent("one", {"website"}, st, ToolRecorder()).website.collect("acme.com")
    n = len(f.calls)
    await ts.for_agent("two", {"website"}, st, ToolRecorder()).website.collect("acme.com")
    assert len(f.calls) == n  # second agent reused the first agent's fetches


async def test_budget_is_enforced_and_reported():
    s = FakeSearch(lambda q, news: [hit("Acme news", "Acme launches product", date="2026-11-01")])
    st = state((1, 5))
    tb = toolset(s, None).for_agent("n", {"news_search"}, st, ToolRecorder())
    await tb.news.collect("Acme")  # two queries but a budget of one
    assert len(s.calls) == 1 and any("budget" in n for n in tb.limitations())


async def test_unconfigured_search_is_reported_not_faked():
    rec = ToolRecorder()
    tb = toolset(None, None, "none").for_agent("n", {"news_search"}, state(), rec)
    assert await tb.news.collect("Acme") == []
    assert any("not configured" in n for n in tb.limitations()) and rec.uses[0].ok is False


async def test_news_tool_drops_results_about_other_companies_and_dedupes():
    s = FakeSearch(lambda q, news: [hit("Acme Corp opens office", "Acme Corp expands", url="https://a.org/1", date="2026-10-01"),
                                    hit("Acme Corp opens office", "dup", url="https://a.org/1", date="2026-10-01"),
                                    hit("Banana Inc raises money", "unrelated company", url="https://a.org/2", date="2026-10-02")])
    tb = toolset(s, None).for_agent("n", {"news_search"}, state((5, 5)), ToolRecorder())
    docs = await tb.news.collect("Acme Corp (sample)")
    assert [d.url for d in docs] == ["https://a.org/1"] and docs[0].meta["age_days"] == 60


async def test_job_tool_extracts_titles_and_claimed_counts():
    s = FakeSearch(lambda q, news: [hit("Acme careers", "Acme is hiring: Data Engineer; Sales Manager - 12 open positions", url="https://acme.com/careers"),
                                    hit("Acme history", "Acme was founded long ago", url="https://acme.com/history")])
    tb = toolset(s, None).for_agent("j", {"job_search"}, state((5, 5)), ToolRecorder())
    docs = await tb.jobs.collect("Acme")
    assert len(docs) == 1 and docs[0].meta["open_roles_claimed"] == 12
    assert docs[0].meta["job_titles"] == ["Data Engineer", "Sales Manager"]  # boilerplate and company name stripped


async def test_agents_only_get_the_tools_they_are_granted():
    tb = toolset(FakeSearch(), FakeFetcher()).for_agent("news", {"news_search"}, state(), ToolRecorder())
    for denied in (tb.website, tb.jobs, tb.search):
        with pytest.raises(ToolNotAllowed):
            denied.collect("x")


# ---------- simulated adapter is loudly labelled ----------
async def test_simulated_documents_are_flagged_and_cannot_be_mistaken_for_real():
    ts = ToolSet(SimulatedSearch(NOW), SimulatedFetcher(), "simulated", "simulated")
    tb = ts.for_agent("x", {"website", "news_search", "job_search", "web_search"}, state((20, 20)), ToolRecorder())
    docs = (await tb.website.collect("atlasfreight.example") + await tb.news.collect("Atlas Freight Systems")
            + await tb.jobs.collect("Atlas Freight Systems") + await tb.search.collect('"Atlas Freight Systems" overview'))
    assert docs and all(d.simulated for d in docs)
    assert all((d.url or "").startswith(("https://simulated.invalid/", "https://atlasfreight.example")) for d in docs)
    assert ts.simulated and "SIMULATED" in ts.describe()["mode"].upper() or ts.mode == "simulated"
    assert set(COMPANIES) == {"atlas freight systems", "meridian retail group", "brightleaf studio"}
