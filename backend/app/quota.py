from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from .db import Database

PACIFIC = ZoneInfo("America/Los_Angeles")
MINUTE = timedelta(minutes=1)


class QuotaDelay(Exception):
    def __init__(self, code: str, seconds: float) -> None:
        super().__init__(code)
        self.code = code
        self.seconds = seconds


class ProviderQuota:
    """One serialized ledger for the single configured Gemini project."""

    def __init__(self, database: Database) -> None:
        self.db = database
        self.settings = database.settings

    async def _locked_row(self, conn):
        await conn.execute("""INSERT INTO provider_usage (provider, pacific_day)
            VALUES ('gemini', (clock_timestamp() AT TIME ZONE 'America/Los_Angeles')::date)
            ON CONFLICT DO NOTHING""")
        await conn.execute("SELECT provider FROM provider_usage WHERE provider = 'gemini' FOR UPDATE")
        return await (await conn.execute(
            "SELECT *, clock_timestamp() AS current_time FROM provider_usage WHERE provider = 'gemini'",
        )).fetchone()

    async def reserve(self, tokens: int) -> None:
        if tokens > self.settings.gemini_input_tokens_per_minute:
            raise QuotaDelay("GEMINI_INPUT_TOKEN_LIMIT", float("inf"))
        async with self.db.connection() as conn:
            row = await self._locked_row(conn)
            now = row["current_time"]
            day = now.astimezone(PACIFIC).date()
            requests = row["reserved_requests"] if day == row["pacific_day"] else 0
            recent = [
                (datetime.fromisoformat(at), count) for at, count in row["minute_reservations"]
                if datetime.fromisoformat(at) > now - MINUTE
            ]
            delays = []
            if row["cooldown_until"] and row["cooldown_until"] > now:
                delays.append((row["cooldown_until"], "GEMINI_PROVIDER_COOLDOWN"))
            if requests >= self.settings.gemini_requests_per_day:
                delays.append((datetime.combine(day + timedelta(days=1), time.min, PACIFIC), "GEMINI_DAILY_LIMIT"))
            if row["last_request_at"]:
                next_request = row["last_request_at"] + timedelta(seconds=min(1, 60 / self.settings.gemini_requests_per_minute))
                if next_request > now:
                    delays.append((next_request, "GEMINI_REQUEST_PACING"))
            if len(recent) >= self.settings.gemini_requests_per_minute:
                at = recent[-self.settings.gemini_requests_per_minute][0]
                delays.append((at + MINUTE, "GEMINI_REQUEST_PACING"))
            total = tokens + sum(count for _, count in recent)
            for at, count in recent:
                if total <= self.settings.gemini_input_tokens_per_minute:
                    break
                total -= count
                if total <= self.settings.gemini_input_tokens_per_minute:
                    delays.append((at + MINUTE, "GEMINI_TOKEN_PACING"))
            if delays:
                until, code = max(delays)
                raise QuotaDelay(code, max(0.05, (until - now).total_seconds()))
            recent.append((now, tokens))
            await conn.execute("""UPDATE provider_usage SET pacific_day = %s, reserved_requests = %s,
                minute_reservations = %s, last_request_at = %s WHERE provider = 'gemini'""",
                (day, requests + 1, Jsonb([(at.isoformat(), count) for at, count in recent]), now),
            )

    async def pause(self, seconds: float) -> None:
        async with self.db.connection() as conn:
            row = await self._locked_row(conn)
            await conn.execute("""UPDATE provider_usage SET cooldown_until = greatest(cooldown_until, %s)
                WHERE provider = 'gemini'""", (row["current_time"] + timedelta(seconds=seconds),))
