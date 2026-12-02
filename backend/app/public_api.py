import math
from time import monotonic

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse

from .config import Settings


class PublicLimits:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.reset_at = 0.0
        self.total = self.mutations = 0
        self.clients: dict[str, tuple[int, int]] = {}

    def admit(self, peer: str, mutation: bool) -> int | None:
        now = monotonic()
        if now >= self.reset_at:
            self.reset_at = now + 60
            self.total = self.mutations = 0
            self.clients.clear()
        total, writes = self.clients.get(peer, (0, 0))
        if (
            self.total >= self.settings.public_requests_per_minute_global
            or total >= self.settings.public_requests_per_minute_per_ip
            or (mutation and (
                self.mutations >= self.settings.public_mutations_per_minute_global
                or writes >= self.settings.public_mutations_per_minute_per_ip
            ))
        ):
            return max(1, math.ceil(self.reset_at - now))
        self.total += 1
        self.mutations += mutation
        self.clients[peer] = (total + 1, writes + mutation)
        return None


class PublicBoundary:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope["path"]
        api = path == "/api" or path.startswith("/api/")
        retry_after = None
        if api and path != "/api/health":
            # Uvicorn resolves forwarded IPs only for configured trusted proxies.
            client = scope.get("client")
            peer = client[0] if client else "unknown"
            mutation = scope["method"] not in {"GET", "HEAD", "OPTIONS"}
            retry_after = scope["app"].state.public_limits.admit(peer, mutation)

        async def secure_send(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
                headers["X-Frame-Options"] = "DENY"
                if api:
                    headers["Cache-Control"] = "no-store"
            await send(message)

        if retry_after is not None:
            response = JSONResponse(
                {"error": {"code": "rate_limited", "message": "Too many requests. Try again shortly."}},
                status_code=429, headers={"Retry-After": str(retry_after)},
            )
            await response(scope, receive, secure_send)
            return
        await self.app(scope, receive, secure_send)
