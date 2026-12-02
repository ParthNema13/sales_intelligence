"""SSRF-safe page fetcher for the customer's own website.

Safeguards: http(s) only, ports 80/443 only, hostname resolved and EVERY address must be public,
the request is pinned to the validated IP (defeats DNS rebinding), redirects are followed manually and
re-validated, response size and time are capped, only HTML is accepted, robots.txt is honoured.
"""
import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from urllib.parse import SplitResult, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpx

from app.research.tools.base import FetchedPage, RateLimiter, ToolError

USER_AGENT = "SalesIntelligenceResearchBot/1.0 (+company research; respects robots.txt)"
Resolver = Callable[[str, int], Awaitable[list[str]]]


class FetchError(ToolError):
    pass


class FetchBlocked(FetchError):
    pass


async def default_resolver(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return sorted({i[4][0] for i in infos})


class SafeFetcher:
    simulated = False

    def __init__(self, *, timeout: float = 10.0, max_bytes: int = 500_000, max_redirects: int = 3,
                 resolver: Resolver | None = None, transport: httpx.AsyncBaseTransport | None = None,
                 min_interval: float = 1.0, respect_robots: bool = True,
                 allow_private: bool = False, ssl_verify=True):
        self.timeout, self.max_bytes, self.max_redirects = timeout, max_bytes, max_redirects
        self._resolver = resolver or default_resolver
        self._transport = transport
        self._limiter = RateLimiter(min_interval)
        self.respect_robots = respect_robots
        self._allow_private = allow_private  # tests only
        self._ssl_verify = ssl_verify
        self._robots: dict[str, RobotFileParser | None] = {}

    # ---- validation ----
    def _check_url(self, url: str) -> SplitResult:
        parts = urlsplit(url.strip())
        if parts.scheme not in ("http", "https"):
            raise FetchBlocked("Only http and https URLs are allowed")
        if not parts.hostname:
            raise FetchBlocked("URL has no host")
        if parts.username or parts.password:
            raise FetchBlocked("URLs with credentials are not allowed")
        port = parts.port or (443 if parts.scheme == "https" else 80)
        if port not in (80, 443) and not self._allow_private:
            raise FetchBlocked("Only ports 80 and 443 are allowed")
        return parts

    async def _resolve_public(self, parts: SplitResult) -> list[str]:
        port = parts.port or (443 if parts.scheme == "https" else 80)
        try:
            ips = await self._resolver(parts.hostname, port)
        except OSError:
            raise FetchError(f"Could not resolve {parts.hostname}")
        if not ips:
            raise FetchError(f"Could not resolve {parts.hostname}")
        for ip in ips:
            addr = ipaddress.ip_address(ip)
            if not self._allow_private and (not addr.is_global or addr.is_multicast):
                raise FetchBlocked("The host resolves to a non-public address and was not contacted")
        return ips

    # ---- fetching ----
    async def _get(self, url: str, html_only: bool) -> FetchedPage:
        current = url
        async with httpx.AsyncClient(timeout=self.timeout, transport=self._transport,
                                     follow_redirects=False, verify=self._ssl_verify) as client:
            for _ in range(self.max_redirects + 1):
                parts = self._check_url(current)
                ips = await self._resolve_public(parts)
                await self._limiter.wait(parts.hostname)
                ip = ips[0]
                ip_host = f"[{ip}]" if ":" in ip else ip
                default_port = 443 if parts.scheme == "https" else 80
                netloc = f"{ip_host}:{parts.port}" if parts.port and parts.port != default_port else ip_host
                target = urlunsplit((parts.scheme, netloc, parts.path or "/", parts.query, ""))
                host_header = parts.hostname + (f":{parts.port}" if parts.port and parts.port != default_port else "")
                headers = {"Host": host_header, "User-Agent": USER_AGENT,
                           "Accept": "text/html,application/xhtml+xml" if html_only else "text/plain,*/*;q=0.5"}
                ext = {"sni_hostname": parts.hostname} if parts.scheme == "https" else {}
                try:
                    async with client.stream("GET", target, headers=headers, extensions=ext) as resp:
                        loc = resp.headers.get("location")
                        if resp.status_code in (301, 302, 303, 307, 308) and loc:
                            current = urljoin(current, loc)
                            continue
                        if resp.status_code >= 400:
                            raise FetchError(f"HTTP {resp.status_code}")
                        ctype = resp.headers.get("content-type", "").lower()
                        if html_only and not (ctype.startswith("text/html") or "xhtml" in ctype):
                            raise FetchError(f"Not an HTML page ({ctype or 'unknown type'})")
                        body, truncated = b"", False
                        async for chunk in resp.aiter_bytes():
                            body += chunk
                            if len(body) > self.max_bytes:
                                body, truncated = body[: self.max_bytes], True
                                break
                        charset = "utf-8"
                        if "charset=" in ctype:
                            charset = ctype.split("charset=")[-1].split(";")[0].strip() or "utf-8"
                        try:
                            html = body.decode(charset, errors="replace")
                        except LookupError:
                            html = body.decode("utf-8", errors="replace")
                        return FetchedPage(url=url, final_url=current, status=resp.status_code,
                                           headers={k.lower(): v for k, v in resp.headers.items()},
                                           html=html, truncated=truncated)
                except httpx.TimeoutException:
                    raise FetchError("Timed out")
                except httpx.HTTPError as exc:
                    raise FetchError(f"Request failed ({type(exc).__name__})")
        raise FetchError("Too many redirects")

    async def _robots_ok(self, url: str) -> bool:
        parts = urlsplit(url)
        host = parts.netloc.lower()
        if host not in self._robots:
            parser: RobotFileParser | None = None
            try:
                page = await self._get(f"{parts.scheme}://{host}/robots.txt", html_only=False)
                parser = RobotFileParser()
                parser.parse(page.html.splitlines())
            except ToolError:
                parser = None  # no robots.txt (or unreachable): nothing forbids us
            self._robots[host] = parser
        parser = self._robots[host]
        return True if parser is None else parser.can_fetch(USER_AGENT, url)

    async def fetch(self, url: str) -> FetchedPage:
        parts = self._check_url(url)
        if self.respect_robots and not await self._robots_ok(url):
            raise FetchBlocked("Disallowed by the site's robots.txt")
        return await self._get(url, html_only=True)
