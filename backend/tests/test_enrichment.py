import asyncio

import pytest

from backend.app.config import Settings
from backend.app.dns_lookup import DNSResult
from backend.app.enrichment import Enricher
from backend.app.safe_http import SafeHTTPError, SafeResponse
from backend.app.schemas import Extracted


class FixtureDNS:
    def __init__(self, results=None):
        self.results = results or {}
        self.calls = []

    async def query(self, host, kind):
        self.calls.append((host, kind))
        return self.results.get((host, kind), DNSResult("missing"))


class FixtureWebsite:
    def __init__(self, response):
        self.response = response
        self.calls = []

    async def request(self, method, url, **options):
        self.calls.append((method, url, options))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def extracted(email="mira@example.org", company_domain="example.org"):
    return Extracted(
        contact_name=None, email=email, company_name=None, company_domain=company_domain,
        intent="SALES", urgency="LOW", budget=None, summary="Requests a quote.",
        confidence_score=0.75, missing_fields=["contact_name", "company_name", "budget"],
    )


def test_verifies_mx_host_and_captures_public_website_status_and_title():
    dns = FixtureDNS({
        ("example.org", "MX"): DNSResult("ok", ("10 mx.example.org.",)),
        ("mx.example.org.", "A"): DNSResult("ok", ("93.184.216.34",)),
    })
    site = FixtureWebsite(SafeResponse(200, "text/html", b"<title> Acme &amp; Co </title>"))
    result = asyncio.run(Enricher(Settings(_env_file=None), dns, site).enrich(extracted()))
    assert result.value.domain_valid is True
    assert result.value.website_live is True
    assert result.value.website_status_code == 200
    assert result.value.website_title == "Acme & Co"
    assert result.value.enrichment_errors == []
    assert ("example.org", "AAAA") in dns.calls
    assert result.events[0].details["dns"]["MX"]["records"] == ("10 mx.example.org.",)
    assert site.calls[0][2]["timeout"] == 5


@pytest.mark.parametrize(("answer", "code", "state"), [
    (DNSResult("nxdomain"), "EMAIL_NXDOMAIN", "negative"),
    (DNSResult("missing"), "EMAIL_MX_MISSING", "negative"),
    (DNSResult("ok", ("0 .",)), "EMAIL_NULL_MX", "negative"),
    (DNSResult("timeout"), "EMAIL_DNS_TIMEOUT", "timeout"),
    (DNSResult("error"), "EMAIL_DNS_ERROR", "failed"),
    (DNSResult("ok", ("10 mx.example.org.",)), "EMAIL_MX_UNRESOLVED", "negative"),
])
def test_dns_failures_are_distinguished(answer, code, state):
    dns = FixtureDNS({("example.org", "MX"): answer})
    site = FixtureWebsite(SafeHTTPError("TIMEOUT"))
    result = asyncio.run(Enricher(Settings(_env_file=None), dns, site).enrich(extracted()))
    assert result.value.enrichment_errors == [code, "WEBSITE_TIMEOUT"]
    assert result.email_state == state
    assert result.website_state == "timeout"
    assert result.value.domain_valid is False
    assert result.value.website_status_code is None


def test_free_domain_flag_and_missing_website():
    dns = FixtureDNS()
    site = FixtureWebsite(None)
    result = asyncio.run(Enricher(Settings(_env_file=None), dns, site).enrich(extracted("mira@gmail.com", None)))
    assert result.value.is_free_email is True
    assert result.events[1].outcome == "skipped"
    assert site.calls == []


def test_invalid_email_is_rejected_before_dns():
    dns = FixtureDNS()
    site = FixtureWebsite(None)
    result = asyncio.run(Enricher(Settings(_env_file=None), dns, site).enrich(extracted("invalid", None)))
    assert result.value.enrichment_errors == ["EMAIL_INVALID"]
    assert dns.calls == []
