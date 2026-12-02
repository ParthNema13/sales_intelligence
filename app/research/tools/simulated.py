"""SIMULATED research adapter for development and tests.

Everything here is FICTIONAL and exists only to exercise the pipeline when no live search provider is
configured. It must be enabled explicitly (SEARCH_PROVIDER=simulated), every document it produces is flagged
simulated=True, URLs use the reserved .invalid TLD, and the report carries a prominent SIMULATED banner.
It is never used as a silent fallback for real research.
"""
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from app.research.tools.base import FetchedPage, SearchHit, ToolError
from app.research.tools.collectors import core_name


def _page(title, desc, body, scripts=(), links=()):
    s = "".join(f'<script src="{x}"></script>' for x in scripts)
    a = "".join(f'<a href="{h}">{t}</a>' for h, t in links)
    return (f'<html><head><title>{title}</title><meta name="description" content="{desc}">{s}</head>'
            f'<body>{a}{body}</body></html>')


NAV = [("/about", "About us"), ("/careers", "Careers"), ("/solutions", "Solutions")]

COMPANIES = {
    "atlas freight systems": {
        "domain": "atlasfreight.example", "headers": {"server": "cloudflare"},
        "pages": {
            "/": _page("Atlas Freight Systems - Global freight forwarding",
                       "Atlas Freight Systems moves freight across five countries with warehousing and customs services.",
                       "<h1>Global freight forwarding</h1><p>Founded in 1998 and headquartered in Rotterdam.</p>",
                       scripts=["https://www.googletagmanager.com/gtm.js?id=GTM-SIM", "/wp-content/themes/atlas/app.js"], links=NAV),
            "/about": _page("About Atlas Freight Systems", "Our story",
                            "<p>Atlas Freight Systems began in 1998 as a Rotterdam trucking firm. Today we run freight forwarding, "
                            "warehousing and customs brokerage for retail and industrial customers.</p>"
                            "<p>Our 7,000 people in the Netherlands, United States, Germany, India and Singapore rely on shared shipment data.</p>"),
            "/careers": _page("Careers at Atlas Freight Systems", "Join Atlas",
                              "<h2>Open roles</h2><ul><li>Senior Data Engineer</li><li>Data Engineer (Kafka)</li><li>Analytics Engineer</li>"
                              "<li>Data Analyst - Finance</li><li>Head of Data Platform</li><li>Warehouse Operations Manager</li>"
                              "<li>Regional Sales Manager APAC</li><li>Customs Compliance Specialist</li></ul>"
                              "<p>Our stack includes Snowflake, Kafka, Airflow and BigQuery. Python experience required.</p>"),
        },
        "news": [
            (45, "Atlas Freight Systems opens regional hub in Singapore",
             "Atlas Freight Systems has opened a regional logistics hub in Singapore, expanding its warehousing footprint in Asia-Pacific."),
            (120, "Atlas Freight Systems appoints Chief Data Officer",
             "Atlas Freight Systems has appointed a Chief Data Officer to lead a company-wide data platform programme."),
            (200, "Atlas Freight Systems partners with NimbusCloud on shipment visibility",
             "Atlas Freight Systems announced a partnership with NimbusCloud to improve shipment visibility for customers."),
            (900, "Atlas Freight Systems acquires Baltic Cargo",
             "Atlas Freight Systems completed the acquisition of Baltic Cargo, a regional carrier."),
        ],
        "jobs": ["Careers at Atlas Freight Systems - 18 open positions including Data Engineer and Analytics Engineer roles in Rotterdam and Singapore",
                 "Atlas Freight Systems is hiring: Head of Data Platform; Senior Data Engineer; Regional Sales Manager APAC"],
        "general": ["Atlas Freight Systems is a Rotterdam-headquartered freight forwarder with warehousing and customs brokerage services."],
    },
    "meridian retail group": {
        "domain": "meridianretail.example", "headers": {},
        "pages": {
            "/": _page("Meridian Retail Group - Home goods online", "Meridian sells home goods online through regional storefronts.",
                       "<h1>Home goods, delivered</h1>", scripts=["https://cdn.shopify.com/s/files/app.js",
                       "https://www.googletagmanager.com/gtag/js?id=G-SIM"], links=NAV),
            "/about": _page("About Meridian", "Our story", "<p>Meridian Retail Group was founded in 2012. Our 240 team members run regional storefronts across North America.</p>"),
            "/careers": _page("Careers at Meridian", "Join us", "<ul><li>Business Intelligence Analyst</li><li>Marketing Analyst</li><li>Customer Support Associate</li><li>Warehouse Associate</li></ul>"
                              "<p>We use Salesforce and Looker every day.</p>"),
        },
        "news": [(60, "Meridian Retail Group launches Canadian storefront", "Meridian Retail Group launched a Canadian storefront, its first market outside the United States.")],
        "jobs": ["Careers at Meridian Retail Group - 6 open positions across analytics, marketing and support"],
        "general": ["Meridian Retail Group is a direct-to-consumer home goods retailer based in Columbus."],
    },
    "brightleaf studio": {
        "domain": "brightleaf.example", "headers": {},
        "pages": {
            "/": _page("Brightleaf Studio", "Scheduling software for yoga and fitness studios.", "<h1>Scheduling for studios</h1>",
                       scripts=["/wp-content/plugins/booking/app.js"], links=NAV),
            "/about": _page("About Brightleaf", "Our story", "<p>Brightleaf Studio was founded in 2021 by a team of 12.</p>"),
            "/careers": _page("Careers", "Join us", "<ul><li>Customer Success Manager</li></ul>"),
        },
        "news": [], "jobs": [], "general": ["Brightleaf Studio makes scheduling software for fitness studios."],
    },
}  # "quillbright learning" is deliberately absent: it demonstrates the "nothing found" path.


def _company_for(text: str):
    low = text.lower()
    for key, data in COMPANIES.items():
        if key in low or data["domain"] in low:
            return key, data
    return None, None


class SimulatedSearch:
    provider = "simulated"
    simulated = True

    def __init__(self, now: datetime | None = None):
        self._now = now

    async def search(self, query: str, *, max_results: int = 5, news: bool = False, days: int | None = None) -> list[SearchHit]:
        key, data = _company_for(query)
        if data is None:
            return []
        now = self._now or datetime.now(timezone.utc)
        slug = key.replace(" ", "-")
        name = core_name(key.title())
        hits: list[SearchHit] = []
        if news:
            for i, (age, title, snippet) in enumerate(data["news"]):
                if days is None or age <= days:
                    d = (now - timedelta(days=age)).date().isoformat()
                    hits.append(SearchHit(title, f"https://simulated.invalid/{slug}/news/{i}", snippet, d, "simulated-news", True))
        elif any(w in query.lower() for w in ("career", "hiring", "jobs", "positions")):
            for i, text in enumerate(data["jobs"]):
                hits.append(SearchHit(f"{name} careers", f"https://simulated.invalid/{slug}/careers/{i}", text, None, "simulated-jobs", True))
        else:
            for i, text in enumerate(data["general"]):
                hits.append(SearchHit(f"{name} - company overview", f"https://simulated.invalid/{slug}/overview/{i}", text, None, "simulated-web", True))
        return hits[:max_results]


class SimulatedFetcher:
    simulated = True

    async def fetch(self, url: str) -> FetchedPage:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        for data in COMPANIES.values():
            if host in (data["domain"], "www." + data["domain"]):
                path = (parts.path or "/").rstrip("/") or "/"
                html = data["pages"].get(path)
                if html is None:
                    raise ToolError(f"simulated dataset has no page {path}")
                return FetchedPage(url=url, final_url=url, status=200, headers=data["headers"], html=html, simulated=True)
        raise ToolError("simulated dataset does not know this site")
