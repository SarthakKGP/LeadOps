from collections import deque
from contextlib import asynccontextmanager
from uuid import uuid4

from backend.app.store import Claim
from backend.app.db import StorageUnavailable


class FixtureStore:
    """Test-only persistence for the existing Phase 1 HTTP contract regressions."""

    def __init__(self, settings):
        self.settings = settings
        self.jobs = deque()
        self.records = []

    async def start(self):
        pass

    async def close(self):
        pass

    async def ready(self):
        return True

    @asynccontextmanager
    async def connection(self):
        raise StorageUnavailable()
        yield

    async def submit(self, lead, validation):
        claim = Claim(uuid4(), uuid4(), lead, True, 0, 0, None)
        self.jobs.append(claim)
        return claim.id, True

    async def claim(self, _prefer_interactive):
        return self.jobs.popleft() if self.jobs else None

    async def checkpoint(self, _claim, _payload):
        return True

    async def finish(self, _claim, result, error=None):
        self.records.append(result)
        return True

    async def result(self, lead_id):
        return next((record.response.model_dump(mode="json") for record in self.records
                     if record.response.lead_id == lead_id), None)
