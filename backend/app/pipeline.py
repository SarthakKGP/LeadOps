from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from uuid import UUID, uuid4

from .enrichment import Enricher, EnrichmentResult
from .extraction import ExtractionResult, GeminiExtractor, fallback
from .routing import RULESET_VERSION, is_gibberish, route
from .schemas import Enrichment, Extracted, IngestRequest, IngestResponse
from .trace import StageTimer, TraceEvent


@dataclass(frozen=True)
class PipelineResult:
    original: IngestRequest
    response: IngestResponse
    trace: tuple[TraceEvent, ...]


def pack_extraction(result: ExtractionResult, event: TraceEvent) -> dict:
    def encode(item: TraceEvent) -> dict:
        return asdict(item) | {"started_at": item.started_at.isoformat(), "finished_at": item.finished_at.isoformat()}

    return {
        "extracted": result.extracted.model_dump(mode="json"), "evidence": result.evidence,
        "non_actionable_evidence": result.non_actionable_evidence, "fallback_code": result.fallback_code,
        "attempts": [encode(attempt) for attempt in result.attempts], "event": encode(event),
        "grounding": encode(result.grounding_event) if result.grounding_event else None,
    }


def unpack_extraction(data: dict) -> tuple[ExtractionResult, TraceEvent]:
    def decode(item: dict) -> TraceEvent:
        return TraceEvent(**(item | {"started_at": datetime.fromisoformat(item["started_at"]),
                                     "finished_at": datetime.fromisoformat(item["finished_at"])}))

    return ExtractionResult(
        Extracted.model_validate(data["extracted"]), evidence=data["evidence"],
        non_actionable_evidence=data["non_actionable_evidence"], fallback_code=data["fallback_code"],
        attempts=tuple(decode(attempt) for attempt in data["attempts"]),
        grounding_event=decode(data["grounding"]) if data["grounding"] else None,
    ), decode(data["event"])


def validated_input(timer: StageTimer, lead: IngestRequest, *, prevalidated: bool = False) -> TraceEvent:
    return timer.finish("passed", source=lead.source, raw_text_chars=len(lead.raw_text),
                        external_id_present=lead.external_id is not None, prevalidated=prevalidated)


class Pipeline:
    def __init__(self, extractor: GeminiExtractor, enricher: Enricher) -> None:
        self.extractor = extractor
        self.enricher = enricher

    async def process(
        self, lead: IngestRequest, *, lead_id: UUID | None = None, validation: TraceEvent | None = None,
        checkpoint: dict | None = None, save_extraction: Callable[[dict], Awaitable[None]] | None = None,
        fallback_code: str | None = None,
    ) -> PipelineResult:
        validation = validation or validated_input(StageTimer("input_validation"), lead, prevalidated=True)
        gibberish = is_gibberish(lead.raw_text) and fallback_code is None
        if checkpoint is not None and fallback_code is None:
            extraction, extraction_event = unpack_extraction(checkpoint)
        else:
            extraction_timer = StageTimer("extraction")
            skip_code = "GIBBERISH_PRECHECK" if gibberish else fallback_code
            extraction = fallback(skip_code) if skip_code else await self.extractor.extract(lead.raw_text)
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
            if save_extraction:
                await save_extraction(pack_extraction(extraction, extraction_event))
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
