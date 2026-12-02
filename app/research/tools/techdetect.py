"""Evidence-based technology detection. A technology is only reported when a concrete marker was
seen in fetched content; the marker is kept as the evidence excerpt."""
import re
from dataclasses import dataclass

# (name, category, where, lowercase marker). where: html | header
FINGERPRINTS: list[tuple[str, str, str, str]] = [
    ("Shopify", "E-commerce platform", "html", "cdn.shopify.com"),
    ("WordPress", "CMS", "html", "/wp-content/"),
    ("Wix", "Website builder", "html", "static.wixstatic.com"),
    ("Squarespace", "Website builder", "html", "static1.squarespace.com"),
    ("Webflow", "Website builder", "html", "assets.website-files.com"),
    ("HubSpot", "Marketing automation / CRM", "html", "js.hs-scripts.com"),
    ("Pardot (Salesforce)", "Marketing automation", "html", "pi.pardot.com"),
    ("Marketo", "Marketing automation", "html", "munchkin.marketo.net"),
    ("Google Tag Manager", "Tag management", "html", "googletagmanager.com/gtm.js"),
    ("Google Analytics", "Analytics", "html", "google-analytics.com/analytics.js"),
    ("Google Analytics", "Analytics", "html", "googletagmanager.com/gtag/js"),
    ("Segment", "Customer data platform", "html", "cdn.segment.com"),
    ("Mixpanel", "Product analytics", "html", "cdn.mxpnl.com"),
    ("Amplitude", "Product analytics", "html", "cdn.amplitude.com"),
    ("Hotjar", "Behaviour analytics", "html", "static.hotjar.com"),
    ("FullStory", "Behaviour analytics", "html", "fullstory.com/s/fs.js"),
    ("Intercom", "Customer messaging", "html", "widget.intercom.io"),
    ("Drift", "Conversational marketing", "html", "js.driftt.com"),
    ("Zendesk", "Customer support", "html", "static.zdassets.com"),
    ("Stripe", "Payments", "html", "js.stripe.com"),
    ("Next.js", "Web framework", "html", "/_next/static/"),
    ("Nuxt", "Web framework", "html", "/_nuxt/"),
    ("Angular", "Web framework", "html", "ng-version="),
    ("React", "Web framework", "html", "data-reactroot"),
    ("jQuery", "JavaScript library", "html", "jquery"),
    ("Bootstrap", "CSS framework", "html", "bootstrap"),
    ("Sentry", "Error monitoring", "html", "browser.sentry-cdn.com"),
    ("Datadog RUM", "Monitoring", "html", "datadoghq-browser-agent.com"),
    ("Cloudflare", "CDN / security", "header", "cloudflare"),
    ("Amazon CloudFront", "CDN", "header", "cloudfront"),
    ("Vercel", "Hosting", "header", "vercel"),
    ("Netlify", "Hosting", "header", "netlify"),
]

# Terms looked for in careers / job-posting text (mentions indicate use or intent, not deployment).
TECH_TERMS: list[tuple[str, str]] = [
    ("Snowflake", "Data warehouse"), ("BigQuery", "Data warehouse"), ("Redshift", "Data warehouse"),
    ("Databricks", "Data platform"), ("Kafka", "Streaming"), ("Airflow", "Orchestration"), ("dbt", "Data transformation"),
    ("Spark", "Data processing"), ("Hadoop", "Data processing"), ("PostgreSQL", "Database"), ("Postgres", "Database"),
    ("MySQL", "Database"), ("MongoDB", "Database"), ("Oracle", "Database / ERP"), ("SQL Server", "Database"),
    ("Kubernetes", "Infrastructure"), ("Docker", "Infrastructure"), ("Terraform", "Infrastructure"),
    ("AWS", "Cloud"), ("Azure", "Cloud"), ("GCP", "Cloud"), ("Google Cloud", "Cloud"),
    ("Salesforce", "CRM"), ("HubSpot", "CRM"), ("SAP", "ERP"), ("NetSuite", "ERP"), ("Workday", "HR / ERP"),
    ("Tableau", "BI"), ("Power BI", "BI"), ("Looker", "BI"), ("Google Sheets", "Spreadsheets"),
    ("Python", "Language"), ("Scala", "Language"), ("Java", "Language"),
]
_TERM_RES = [(n, c, re.compile(r"(?<![A-Za-z0-9])" + re.escape(n) + r"(?![A-Za-z0-9])", re.I)) for n, c in TECH_TERMS]


@dataclass(frozen=True)
class TechHit:
    name: str
    category: str
    marker: str


def detect_from_page(html: str, headers: dict[str, str]) -> list[TechHit]:
    low = html.lower()
    header_blob = " ".join(f"{k}: {v}" for k, v in headers.items() if k in ("server", "via", "x-powered-by", "x-vercel-id", "x-amz-cf-id", "cf-ray")).lower()
    hits: dict[str, TechHit] = {}
    for name, category, where, marker in FINGERPRINTS:
        haystack = low if where == "html" else header_blob
        if marker in haystack and name not in hits:
            hits[name] = TechHit(name, category, f"{'HTTP header' if where == 'header' else 'page source'} contains '{marker}'")
    if "x-amz-cf-id" in header_blob and "Amazon CloudFront" not in hits:
        hits["Amazon CloudFront"] = TechHit("Amazon CloudFront", "CDN", "HTTP header 'x-amz-cf-id' present")
    if "cf-ray" in header_blob and "Cloudflare" not in hits:
        hits["Cloudflare"] = TechHit("Cloudflare", "CDN / security", "HTTP header 'cf-ray' present")
    return list(hits.values())


def find_tech_mentions(text: str) -> list[tuple[str, str]]:
    seen: dict[str, str] = {}
    for name, category, rx in _TERM_RES:
        canonical = "PostgreSQL" if name == "Postgres" else name
        if canonical not in seen and rx.search(text):
            seen[canonical] = category
    return list(seen.items())
