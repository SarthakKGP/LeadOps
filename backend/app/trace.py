from dataclasses import dataclass, field
from datetime import UTC, datetime
from time import perf_counter
from typing import Any


@dataclass(frozen=True)
class TraceEvent:
    stage: str
    outcome: str
    started_at: datetime
    finished_at: datetime
    duration_ms: float
    details: dict[str, Any] = field(default_factory=dict)


class StageTimer:
    def __init__(self, stage: str) -> None:
        self.stage = stage
        self.started_at = datetime.now(UTC)
        self.started = perf_counter()

    def finish(self, outcome: str, **details: Any) -> TraceEvent:
        return TraceEvent(
            self.stage,
            outcome,
            self.started_at,
            datetime.now(UTC),
            round((perf_counter() - self.started) * 1000, 3),
            details,
        )
