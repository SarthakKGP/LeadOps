import asyncio
import json

import httpx
import pytest

from backend.app.config import Settings
from backend.app.extraction import GeminiExtractor
from backend.app.schemas import NULLABLE_FIELDS

RAW = "I'm Mira from Acme Studio. Can you quote an integration? Email Mira@EXAMPLE.ORG."
VALID = {
    "contact_name": "Mira",
    "email": "Mira@example.org",
    "company_name": "Acme Studio",
    "company_domain": None,
    "intent": "SALES",
    "urgency": "LOW",
    "budget": None,
    "summary": "Requests a quote for an integration.",
    "confidence_score": 0.91,
    "missing_fields": ["email"],
    "intent_evidence": "Can you quote an integration?",
    "non_actionable_evidence": None,
}


def provider_output(candidate):
    return httpx.Response(200, json={
        "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(candidate)}]}}],
    })


def extract_using_mock(responses, raw=RAW):
    requests = []
    pending = iter(responses)

    def respond(request):
        requests.append(request)
        value = next(pending)
        if isinstance(value, Exception):
            raise value
        return value

    async def run():
        settings = Settings(_env_file=None, gemini_api_key="fixture-key")
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            return await GeminiExtractor(settings, client).extract(raw)

    return asyncio.run(run()), requests


def test_structured_request_grounding_and_recomputed_missing_fields():
    result, requests = extract_using_mock([provider_output(VALID)])
    body = json.loads(requests[0].content)
    assert requests[0].headers["x-goog-api-key"] == "fixture-key"
    assert "fixture-key" not in str(requests[0].url)
    assert requests[0].extensions["timeout"] == dict.fromkeys(("connect", "read", "write", "pool"), 8.0)
    assert body["contents"] == [{"role": "user", "parts": [{"text": RAW}]}]
    assert RAW not in body["systemInstruction"]["parts"][0]["text"]
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert "tools" not in body
    assert result.extracted.email == "Mira@example.org"
    assert result.extracted.company_domain == "example.org"
    assert result.extracted.missing_fields == ["budget"]
    assert result.attempts[0].details["schema_valid"] is True


def test_hallucinated_fields_and_partial_addresses_are_removed():
    candidate = VALID | {
        "email": "ira@example.org", "contact_name": "Mir", "company_domain": "example.org",
        "company_name": "Imaginary", "budget": "$900",
    }
    result, _ = extract_using_mock([provider_output(candidate)])
    assert result.extracted.missing_fields == list(NULLABLE_FIELDS)
    assert result.removed_fields == NULLABLE_FIELDS


def test_grounded_hostname_can_end_a_sentence():
    result, _ = extract_using_mock(
        [provider_output(VALID | {"company_domain": "ACME.ORG"})], RAW + " Our site is acme.org."
    )
    assert result.extracted.company_domain == "acme.org"


def test_unsupported_classification_evidence_becomes_unknown():
    result, _ = extract_using_mock([provider_output(VALID | {"intent_evidence": "a fabricated quote"})])
    assert result.extracted.intent == "UNKNOWN"
    assert result.evidence is None


@pytest.mark.parametrize(("field", "invalid"), [
    ("intent", "SELL"), ("urgency", "FAST"), ("confidence_score", -0.1),
    ("confidence_score", 1.01), ("confidence_score", "0.8"), ("confidence_score", True),
    ("confidence_score", float("nan")), ("confidence_score", float("inf")),
])
def test_invalid_schema_retries_then_falls_back(field, invalid):
    response = provider_output(VALID | {field: invalid})
    result, requests = extract_using_mock([response, response])
    assert len(requests) == 2
    assert result.fallback_code == "GEMINI_INVALID_SCHEMA"
    assert result.extracted.intent == "UNKNOWN"
    assert result.extracted.confidence_score == 0.0
    assert result.extracted.missing_fields == list(NULLABLE_FIELDS)


def test_missing_required_key_then_recovery():
    response = provider_output({key: value for key, value in VALID.items() if key != "email"})
    result, requests = extract_using_mock([response, provider_output(VALID)])
    assert len(requests) == 2
    assert result.fallback_code is None
    assert [attempt.outcome for attempt in result.attempts] == ["failed", "passed"]


@pytest.mark.parametrize(("response", "code"), [
    (httpx.Response(200, content=b"{"), "GEMINI_INVALID_RESPONSE"),
    (httpx.ReadTimeout("fixture timeout"), "GEMINI_TIMEOUT"),
    (httpx.Response(503), "GEMINI_TRANSIENT_HTTP"),
    (httpx.Response(429, headers={"Retry-After": "0"}), "GEMINI_RATE_LIMIT"),
])
def test_retryable_provider_failures(response, code):
    result, requests = extract_using_mock([response, provider_output(VALID)])
    assert len(requests) == 2
    assert result.attempts[0].details["error_code"] == code
    assert result.fallback_code is None


def test_long_retry_after_falls_back_immediately():
    result, requests = extract_using_mock([httpx.Response(429, headers={"Retry-After": "60"})])
    assert len(requests) == 1
    assert result.fallback_code == "GEMINI_RATE_LIMIT"
