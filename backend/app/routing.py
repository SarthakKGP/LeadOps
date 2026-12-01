from dataclasses import dataclass

from .enrichment import EnrichmentResult
from .extraction import ExtractionResult
from .schemas import Status

MINIMUM_CONFIDENCE = 0.75
RULESET_VERSION = 1


@dataclass(frozen=True)
class RoutingResult:
    status: Status
    reason: str
    rule: str
    predicates: dict[str, bool | None]


def is_gibberish(raw_text: str) -> bool:
    meaningful = [char.casefold() for char in raw_text if char.isalnum()]
    return not meaningful or (len(meaningful) >= 6 and len(set(meaningful)) == 1)


def related_hosts(first: str | None, second: str | None) -> bool | None:
    if first is None or second is None:
        return None
    first = first.removeprefix("www.")
    second = second.removeprefix("www.")
    return first == second or first.endswith("." + second) or second.endswith("." + first)


def route(*, gibberish: bool, extraction: ExtractionResult, enrichment: EnrichmentResult) -> RoutingResult:
    extracted = extraction.extracted
    usable = extraction.fallback_code is None
    email_state = enrichment.email_state
    website_state = enrichment.website_state
    email_matches_website = related_hosts(enrichment.email_host, enrichment.website_host)
    website_redirect_matches = related_hosts(enrichment.website_host, enrichment.website_terminal_host)
    safety_block = "blocked" in (email_state, website_state)
    conflict = (
        email_matches_website is False or website_redirect_matches is False
        or (email_state == "negative" and website_state == "verified")
    )
    free = enrichment.value.is_free_email
    business = extracted.intent in {"SALES", "PARTNERSHIP"}
    confidence_met = extracted.confidence_score >= MINIMUM_CONFIDENCE
    has_contact = extracted.email is not None
    verified_business_email = email_state == "verified" and not free
    verified_website = website_state == "verified" and email_matches_website is True and website_redirect_matches is not False
    email_path = verified_business_email and website_state in {"verified", "timeout", "skipped"}
    website_path = verified_website and email_state in {"verified", "timeout"}
    non_actionable = extraction.non_actionable_evidence is not None
    predicates = {
        "gibberish": gibberish,
        "validated_extraction": usable,
        "spam": extracted.intent == "SPAM" if usable else None,
        "no_actionable_request_evidence": non_actionable if usable else None,
        "business_intent": business if usable else None,
        "confidence_at_least_0_75": confidence_met if usable else None,
        "contact_present": has_contact if usable else None,
        "free_email": free if has_contact else None,
        "email_domain_verified": None if email_state in {"failed", "timeout", "skipped"} else email_state == "verified",
        "email_and_website_aligned": email_matches_website,
        "website_redirect_aligned": website_redirect_matches,
        "verified_business_email": None if email_state in {"failed", "timeout", "skipped"} else verified_business_email,
        "website_verified": None if website_state in {"failed", "timeout", "skipped"} else website_state == "verified",
        "website_timeout": website_state == "timeout" if website_state != "skipped" else None,
        "verification_safety_block": safety_block if usable else None,
        "verification_conflict": conflict if usable else None,
        "qualifying_email_path": email_path if usable else None,
        "qualifying_website_path": website_path if usable else None,
    }
    rules: tuple[tuple[bool, Status, str, str], ...] = (
        (gibberish, "REJECTED", "GIBBERISH", "Input contains no meaningful business text."),
        (not usable, "NEEDS_REVIEW", "EXTRACTION_FALLBACK",
         f"Extraction unavailable ({extraction.fallback_code}). The confidence score is a fallback sentinel."),
        (safety_block, "NEEDS_REVIEW", "SAFETY_BLOCK", "A verification target was blocked by the safety policy."),
        (free, "NEEDS_REVIEW", "FREE_EMAIL", "The contact uses a free email provider."),
        (conflict, "NEEDS_REVIEW", "VERIFICATION_CONFLICT", "Company and email verification evidence conflict."),
        (extracted.intent == "SPAM", "REJECTED", "SPAM", "The inquiry was classified as spam."),
        (extracted.intent == "UNKNOWN" and non_actionable, "REJECTED", "NO_ACTIONABLE_REQUEST",
         "The message contains evidence of no actionable business request."),
        (extracted.intent == "SUPPORT", "NEEDS_REVIEW", "SUPPORT", "The inquiry is a support request."),
        (not business or non_actionable, "NEEDS_REVIEW", "UNCERTAIN_INTENT",
         "The available evidence does not establish an actionable sales or partnership inquiry."),
        (not confidence_met, "NEEDS_REVIEW", "LOW_CONFIDENCE", "Extraction confidence is below 0.75."),
        (not has_contact, "NEEDS_REVIEW", "MISSING_CONTACT", "No grounded contact email is available."),
        (email_path, "AUTO_QUALIFIED", "VERIFIED_BUSINESS_EMAIL", "The business email domain has verified MX records."),
        (website_path, "AUTO_QUALIFIED", "VERIFIED_WEBSITE", "The aligned company website responded successfully."),
        (True, "NEEDS_REVIEW", "VERIFICATION_INSUFFICIENT", "Available verification is insufficient to qualify the lead."),
    )
    for applies, status, rule, reason in rules:
        if applies:
            return RoutingResult(status, reason, rule, predicates)
    raise AssertionError("Routing rules must include a default decision")
