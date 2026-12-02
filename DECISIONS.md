# LeadOps engineering decisions

**Architecture.** One FastAPI service serves the React dashboard, inbound API, and workers. PostgreSQL stores leads, submissions, batch outcomes, traces, quota reservations and webhook attempts. This keeps deployment to one free Render service and lets queued work survive a restart. The dashboard reads the same persisted evidence the worker uses.

**CSV concurrency and quotas.** The API validates file size, encoding and headers, writes rows, then returns a batch ID. Two worker slots claim eligible rows with PostgreSQL locks. DNS and HTTP have a separate shared concurrency cap. Every Gemini attempt, including retries, reserves capacity against rolling request and estimated token budgets and a Pacific-day request cap. A 429 creates a shared cooldown. Invalid rows record their own outcomes, while delayed rows retain their place in the queue. If a job loses its lease, another worker can resume from its saved extraction checkpoint.

**Deduplication.** Normalize Unicode and whitespace, preserve case and punctuation, and hash the text with SHA-256. A unique database constraint and atomic write pick a canonical lead across forms, CSV and direct API intake. Replays preserve their own submission source and return the original decision. Identical independent messages can merge, and paraphrases require separate handling. Each qualified lead has one outbox record, and retries reuse its idempotency key.

**LLM reliability.** Gemini supplies structured candidates. Pydantic checks the response, and grounding checks require supporting text for extracted identities and contact details. Backend rules make routing decisions. Malformed output and transient failures receive at most one bounded retry. Exhausted attempts preserve the raw inquiry and send it to review with an explicit fallback confidence.

**Security.** Server-side secrets, hostname-verified database TLS, parameterized SQL, body limits, API throttling and formula-safe exports protect the main boundaries. Outbound calls use validated public addresses, pin the connection after DNS, and block webhook redirects. The public demo accepts synthetic data because visitors share access to leads and settings.

**Observed bug.** HTTPX’s five-second default interrupted Gemini even though LeadOps allowed eight seconds. Passing the configured timeout to HTTPX retained the outer deadline. A real request completed in 6.64 seconds after the fix, and the regression now checks the transport timeout.

**Two more weeks.** I would add delivery alerts, test the public service under sustained load, add retention controls, and introduce tenant-scoped access for a production version.
