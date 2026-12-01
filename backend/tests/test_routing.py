import pytest

from backend.app.enrichment import EnrichmentResult
from backend.app.extraction import ExtractionResult, fallback
from backend.app.routing import is_gibberish, route
from backend.app.schemas import Enrichment, Extracted


def decide(*, intent="SALES", score=0.75, contact=True, free=False, email="verified", website="verified",
           host="example.org", site="example.org", redirected=None, irrelevant=False, gibberish=False, failure=False):
    extracted = Extracted(
        contact_name=None, email=f"mira@{host}" if contact else None, company_name=None, company_domain=site,
        intent=intent, urgency="LOW", budget=None, summary="Fixture.", confidence_score=score,
        missing_fields=["contact_name", "company_name", "budget"],
    )
    extraction = fallback("GEMINI_TIMEOUT") if failure else ExtractionResult(
        extracted, non_actionable_evidence="No request" if irrelevant else None,
    )
    enrichment = EnrichmentResult(
        Enrichment(domain_valid=email == "verified", is_free_email=free, website_live=website == "verified"),
        email, website, host if contact else None, site, website_terminal_host=redirected,
    )
    return route(gibberish=gibberish, extraction=extraction, enrichment=enrichment)


@pytest.mark.parametrize(("changes", "status", "rule"), [
    ({}, "AUTO_QUALIFIED", "VERIFIED_BUSINESS_EMAIL"),
    ({"intent": "PARTNERSHIP", "score": 1}, "AUTO_QUALIFIED", "VERIFIED_BUSINESS_EMAIL"),
    ({"score": 0.749999}, "NEEDS_REVIEW", "LOW_CONFIDENCE"),
    ({"contact": False, "email": "skipped"}, "NEEDS_REVIEW", "MISSING_CONTACT"),
    ({"free": True}, "NEEDS_REVIEW", "FREE_EMAIL"),
    ({"intent": "SUPPORT"}, "NEEDS_REVIEW", "SUPPORT"),
    ({"intent": "UNKNOWN"}, "NEEDS_REVIEW", "UNCERTAIN_INTENT"),
    ({"intent": "SPAM"}, "REJECTED", "SPAM"),
    ({"intent": "UNKNOWN", "irrelevant": True}, "REJECTED", "NO_ACTIONABLE_REQUEST"),
    ({"irrelevant": True}, "NEEDS_REVIEW", "UNCERTAIN_INTENT"),
    ({"gibberish": True}, "REJECTED", "GIBBERISH"),
    ({"failure": True}, "NEEDS_REVIEW", "EXTRACTION_FALLBACK"),
    ({"website": "timeout"}, "AUTO_QUALIFIED", "VERIFIED_BUSINESS_EMAIL"),
    ({"email": "timeout"}, "AUTO_QUALIFIED", "VERIFIED_WEBSITE"),
    ({"website": "negative"}, "NEEDS_REVIEW", "VERIFICATION_INSUFFICIENT"),
    ({"email": "negative"}, "NEEDS_REVIEW", "VERIFICATION_CONFLICT"),
    ({"site": "other.org"}, "NEEDS_REVIEW", "VERIFICATION_CONFLICT"),
    ({"redirected": "other.org"}, "NEEDS_REVIEW", "VERIFICATION_CONFLICT"),
    ({"redirected": "www.example.org"}, "AUTO_QUALIFIED", "VERIFIED_BUSINESS_EMAIL"),
    ({"website": "blocked"}, "NEEDS_REVIEW", "SAFETY_BLOCK"),
    ({"website": "blocked", "intent": "SPAM"}, "NEEDS_REVIEW", "SAFETY_BLOCK"),
    ({"email": "timeout", "website": "timeout"}, "NEEDS_REVIEW", "VERIFICATION_INSUFFICIENT"),
])
def test_routing_table(changes, status, rule):
    decision = decide(**changes)
    assert (decision.status, decision.rule) == (status, rule)
    assert decision.reason


def test_timed_out_website_is_distinct_from_verified_email():
    predicates = decide(website="timeout").predicates
    assert predicates["website_verified"] is None
    assert predicates["website_timeout"] is True
    assert predicates["verified_business_email"] is True
    assert predicates["confidence_at_least_0_75"] is True


@pytest.mark.parametrize(("text", "result"), [(" !!! ...", True), ("aaaaaaa!", True), ("help!", False), ("报价", False)])
def test_gibberish_precheck_is_narrow(text, result):
    assert is_gibberish(text) is result
