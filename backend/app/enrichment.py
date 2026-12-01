import asyncio
from dataclasses import asdict, dataclass
from typing import Literal

from bs4 import BeautifulSoup

from .config import Settings
from .contact import FREE_EMAIL_DOMAINS, normalize_email, normalize_host
from .dns_lookup import DNSLookup, DNSResult
from .safe_http import SafeHTTP, SafeHTTPError, public_ip
from .schemas import Enrichment, Extracted
from .trace import StageTimer, TraceEvent

CheckState = Literal["verified", "negative", "failed", "timeout", "blocked", "skipped"]


@dataclass(frozen=True)
class EnrichmentResult:
    value: Enrichment
    email_state: CheckState = "skipped"
    website_state: CheckState = "skipped"
    email_host: str | None = None
    website_host: str | None = None
    events: tuple[TraceEvent, ...] = ()
    website_terminal_host: str | None = None


@dataclass(frozen=True)
class EmailCheck:
    state: CheckState
    error: str | None = None
    host: str | None = None
    free: bool = False


@dataclass(frozen=True)
class WebsiteCheck:
    state: CheckState
    error: str | None = None
    status: int | None = None
    title: str | None = None


def website_title(body: bytes) -> str | None:
    soup = BeautifulSoup(body, "html.parser")
    if soup.title is None:
        return None
    return " ".join(soup.title.get_text(" ", strip=True).split())[:200] or None


class Enricher:
    def __init__(self, settings: Settings, dns_lookup: DNSLookup, http: SafeHTTP) -> None:
        self.settings = settings
        self.dns = dns_lookup
        self.http = http

    async def _mail_dns(self, host: str, evidence: dict[str, DNSResult]) -> tuple[CheckState, str | None]:
        a, aaaa, mx = await asyncio.gather(*(self.dns.query(host, kind) for kind in ("A", "AAAA", "MX")))
        evidence.update(A=a, AAAA=aaaa, MX=mx)
        if any(not public_ip(ip) for ip in (*a.records, *aaaa.records)):
            return "blocked", "EMAIL_UNSAFE_ADDRESS"
        if "nxdomain" in {a.state, aaaa.state, mx.state}:
            return "negative", "EMAIL_NXDOMAIN"
        if mx.state == "timeout":
            return "timeout", "EMAIL_DNS_TIMEOUT"
        if mx.state == "error":
            return "failed", "EMAIL_DNS_ERROR"
        if not mx.records:
            return "negative", "EMAIL_MX_MISSING"
        # Null MX indicates the domain explicitly does not accept email.
        exchanges = [record.split(maxsplit=1)[-1] for record in mx.records]
        if "." in exchanges:
            return "negative", "EMAIL_NULL_MX"
        exchanges = list(dict.fromkeys(exchanges))[:5]
        queries = [(server, kind) for server in exchanges if normalize_host(server) for kind in ("A", "AAAA")]
        answers = await asyncio.gather(*(self.dns.query(server, kind) for server, kind in queries))
        evidence.update({f"MX:{host}:{kind}": result for (host, kind), result in zip(queries, answers)})
        if any(not public_ip(ip) for result in answers for ip in result.records):
            return "blocked", "EMAIL_MX_UNSAFE_ADDRESS"
        if any(result.records for result in answers):
            return "verified", None
        if any(result.state == "timeout" for result in answers):
            return "timeout", "EMAIL_DNS_TIMEOUT"
        if any(result.state == "error" for result in answers):
            return "failed", "EMAIL_DNS_ERROR"
        return "negative", "EMAIL_MX_UNRESOLVED"

    async def _check_email(self, value: str | None) -> tuple[EmailCheck, TraceEvent]:
        timer = StageTimer("email_verification")
        if not value:
            return EmailCheck("skipped"), timer.finish("skipped", reason="missing_email")
        email = normalize_email(value)
        if not email:
            return EmailCheck("negative", "EMAIL_INVALID"), timer.finish("negative", error_code="EMAIL_INVALID")

        host = email.rsplit("@", 1)[1]
        free = host in FREE_EMAIL_DOMAINS
        evidence: dict[str, DNSResult] = {}
        try:
            async with asyncio.timeout(self.settings.dns_timeout_seconds):
                state, error = await self._mail_dns(host, evidence)
        except TimeoutError:
            state, error = "timeout", "EMAIL_DNS_TIMEOUT"
        return EmailCheck(state, error, host, free), timer.finish(
            state, host=host, is_free_email=free, error_code=error,
            dns={key: asdict(result) for key, result in evidence.items()},
        )

    async def _check_website(self, host: str | None) -> tuple[WebsiteCheck, TraceEvent]:
        timer = StageTimer("website_verification")
        if not host:
            return WebsiteCheck("skipped"), timer.finish("skipped", reason="missing_company_domain")
        netloc = f"[{host}]" if ":" in host else host
        deadline = asyncio.get_running_loop().time() + self.settings.website_timeout_seconds
        try:
            response = await self.http.request(
                "GET", f"https://{netloc}/", timeout=self.settings.website_timeout_seconds,
                max_bytes=self.settings.max_website_bytes, follow_redirects=True,
            )
        except SafeHTTPError as error:
            state: CheckState = "failed"
            if error.blocked:
                state = "blocked"
            elif error.code in {"TIMEOUT", "DNS_TIMEOUT"}:
                state = "timeout"
            code = f"WEBSITE_{error.code}"
            return WebsiteCheck(state, code, error.status), timer.finish(
                state, host=host, error_code=code, status_code=error.status, hops=error.hops,
            )

        title = None
        error_code = f"WEBSITE_{response.body_error}" if response.body_error else None
        if response.body and (not response.content_type or "html" in response.content_type.lower()):
            try:
                async with asyncio.timeout_at(deadline):
                    title = await asyncio.to_thread(website_title, response.body)
            except TimeoutError:
                error_code = "WEBSITE_TITLE_TIMEOUT"
        state = "verified" if 200 <= response.status < 300 else "negative"
        if state == "negative" and error_code is None:
            error_code = f"WEBSITE_HTTP_{response.status}"
        return WebsiteCheck(state, error_code, response.status, title), timer.finish(
            state, host=host, error_code=error_code, status_code=response.status, title=title, hops=response.hops,
        )

    async def enrich(self, extracted: Extracted) -> EnrichmentResult:
        (email, email_event), (website, website_event) = await asyncio.gather(
            self._check_email(extracted.email), self._check_website(extracted.company_domain),
        )
        value = Enrichment(
            domain_valid=email.state == "verified",
            is_free_email=email.free,
            website_live=website.state == "verified",
            website_status_code=website.status,
            website_title=website.title,
            enrichment_errors=[error for error in (email.error, website.error) if error],
        )
        return EnrichmentResult(
            value, email.state, website.state, email.host, extracted.company_domain, (email_event, website_event),
            website_event.details["hops"][-1][0] if website.state == "verified" and website_event.details["hops"] else None,
        )
