import asyncio
import logging
from contextlib import asynccontextmanager
from itertools import count
from math import isfinite
from uuid import UUID

from .db import StorageUnavailable
from .pipeline import Pipeline
from .quota import QuotaDelay
from .store import Claim, LeadStore

logger = logging.getLogger(__name__)


class ClaimLost(Exception):
    pass


class Worker:
    def __init__(self, store: LeadStore, pipeline: Pipeline) -> None:
        self.store = store
        self.pipeline = pipeline
        self.settings = store.settings
        self.wake = asyncio.Event()
        self.turn = count()

    @asynccontextmanager
    async def running(self):
        tasks = [asyncio.create_task(self._poll()) for _ in range(self.settings.pipeline_concurrency)]
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _poll(self) -> None:
        while True:
            try:
                claim = await self.store.claim(next(self.turn) % 4 != 3)
                if claim is not None:
                    await self._work(claim)
                    continue
            except StorageUnavailable:
                await asyncio.sleep(2)
                continue
            except ClaimLost:
                continue
            except Exception as error:
                logger.error("Worker operation failed: %s", type(error).__name__)
                await asyncio.sleep(1)
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=0.5)
            except TimeoutError:
                pass
            self.wake.clear()

    async def _work(self, claim: Claim) -> None:
        async def checkpoint(payload: dict) -> None:
            if not await self.store.checkpoint(claim, payload):
                raise ClaimLost()

        reason = None
        if claim.recovery_count > 2:
            reason = "PROCESSING_RECOVERY_EXHAUSTED"
        else:
            try:
                async with asyncio.timeout(self.settings.job_lease_seconds - 5):
                    result = await self.pipeline.process(
                        claim.lead, lead_id=claim.id, checkpoint=claim.checkpoint, save_extraction=checkpoint,
                    )
            except QuotaDelay as delay:
                remaining = self.settings.max_batch_wait_seconds - claim.age_seconds
                if claim.interactive:
                    remaining = min(remaining, self.settings.ingest_wait_seconds - claim.age_seconds - 8)
                if isfinite(delay.seconds) and 0 < delay.seconds < remaining:
                    await self.store.defer(claim, delay.seconds, delay.code)
                    return
                reason = delay.code
            except (StorageUnavailable, ClaimLost):
                raise
            except Exception as error:
                logger.error("Lead processing failed: %s", type(error).__name__)
                reason = "PROCESSING_TIMEOUT" if isinstance(error, TimeoutError) else "PROCESSING_ERROR"
            else:
                await self.store.finish(claim, result)
                return
        result = await self.pipeline.process(claim.lead, lead_id=claim.id, fallback_code=reason)
        await self.store.finish(claim, result, error=reason)

    async def result(self, lead_id: UUID) -> dict | None:
        self.wake.set()
        try:
            async with asyncio.timeout(self.settings.ingest_wait_seconds):
                while True:
                    result = await self.store.result(lead_id)
                    if result is not None:
                        return result
                    await asyncio.sleep(0.2)
        except TimeoutError:
            return None
