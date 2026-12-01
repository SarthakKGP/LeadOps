from dataclasses import dataclass
from uuid import UUID, uuid4

from .enrichment import Enricher, EnrichmentResult
from .extraction import GeminiExtractor, fallback
from .routing import RULESET_VERSION, is_gibberish, route
from .schemas import Enrichment, IngestRequest, IngestResponse
from .trace import StageTimer, TraceEvent


@dataclass(frozen=True)
class PipelineResult:
    original: IngestRequest
    response: IngestResponse
    trace: tuple[TraceEvent, ...]


def validated_input(timer: StageTimer, lead: IngestRequest, *, prevalidated: bool = False) -> TraceEvent:
    return timer.finish("passed", source=lead.source, raw_text_chars=len(lead.raw_text),
                        external_id_present=lead.external_id is not None, prevalidated=prevalidated)


class Pipeline:
    def __init__(self, extractor: GeminiExtractor, enricher: Enricher) -> None:
        self.extractor = extractor
        self.enricher = enricher

    async def process(
        self, lead: IngestRequest, *, lead_id: UUID | None = None, validation: TraceEvent | None = None,
    ) -> PipelineResult:
        validation = validation or validated_input(StageTimer("input_validation"), lead, prevalidated=True)
        gibberish = is_gibberish(lead.raw_text)
        extraction_timer = StageTimer("extraction")
        extraction = fallback("GIBBERISH_PRECHECK") if gibberish else await self.extractor.extract(lead.raw_text)
        extraction_event = extraction_timer.finish(
            "skipped" if gibberish else "fallback" if extraction.fallback_code else "passed",
            model=None if gibberish else self.extractor.settings.gemini_model,
            attempt_count=len(extraction.attempts),
            retry_count=max(0, len(extraction.attempts) - 1),
            error_code=extraction.fallback_code,
            confidence_score=extraction.extracted.confidence_score,
            confidence_source="fallback_sentinel" if extraction.fallback_code else "model",
            extracted=extraction.extracted.model_dump(),
        )
        schema_event = extraction.grounding_event or StageTimer("schema_and_grounding").finish(
            "skipped", reason=extraction.fallback_code,
        )

        enrichment_timer = StageTimer("enrichment")
        if extraction.fallback_code:
            enrichment = EnrichmentResult(Enrichment())
            enrichment_event = enrichment_timer.finish("skipped", reason="no_validated_extraction")
        else:
            enrichment = await self.enricher.enrich(extraction.extracted)
            enrichment_event = enrichment_timer.finish(
                "with_errors" if enrichment.value.enrichment_errors else "completed",
                errors=enrichment.value.enrichment_errors,
            )

        routing_timer = StageTimer("routing")
        decision = route(gibberish=gibberish, extraction=extraction, enrichment=enrichment)
        routing_event = routing_timer.finish(
            "completed", ruleset_version=RULESET_VERSION, status=decision.status, rule=decision.rule,
            reason=decision.reason, predicates=decision.predicates,
        )
        response_timer = StageTimer("response")
        response = IngestResponse(
            lead_id=lead_id if lead_id is not None else uuid4(), status=decision.status, extracted=extraction.extracted,
            enrichment=enrichment.value, routing_reason=decision.reason,
        )
        return PipelineResult(lead, response, (
            validation, *extraction.attempts, extraction_event, schema_event, *enrichment.events,
            enrichment_event, routing_event, response_timer.finish("completed", status=response.status),
        ))
