# LeadOps engineering specification

Updated for Phase 3 on 2 December 2026. The local `PS.pdf` (five pages) is authoritative. This spec records choices where the assignment gives latitude. See [TRACEABILITY.md](TRACEABILITY.md) for the page-by-page acceptance checks.

## 1. Product and scope

LeadOps takes messy inquiries, extracts a structured lead, checks the available contact and company evidence, and shows why the backend routed the lead. An evaluator can open the live dashboard, run three sample inputs, upload a batch, send a request directly to the public API, review uncertain leads, and configure an outbound receiver without creating an account. The interactive trace is the main product feature. Use synthetic data throughout the public demo.

## 2. Architecture and project layout

Use the proposed React, Vite and Tailwind UI, FastAPI with Pydantic v2, Gemini structured JSON, Supabase PostgreSQL, dnspython, HTTPX, BeautifulSoup, asyncio and Pytest. Add Psycopg 3 with a small async pool for parameterized SQL. Use HTTPX for Gemini's REST API to keep provider calls behind one adapter. Reuse a small shared, tested pinned transport for untrusted requests in enrichment and delivery. Use plain SQL migrations and one FastAPI instance/process with a bounded in-process worker backed by PostgreSQL jobs. Keep Gemini, database and webhook access server-side.

Serve Vite's compiled assets from the same Render FastAPI service, with `/` and `/api/*` both public over HTTPS. This removes a second deploy and cross-origin setup for the live demo. A cold start affects both routes. Supabase persists data independently of the application filesystem. A separate queue service would add little for one demo worker and a 50-row cap.

```text
backend/
  app/
    main.py              # app lifespan, routes, UI serving
    api.py               # ingest, batches, leads, review, export, settings
    schemas.py           # request, extraction and response validation
    pipeline.py          # stage orchestration and trace events
    extraction.py        # provider adapter and grounding
    enrichment.py        # DNS, MX and website evidence
    routing.py           # deterministic rules
    safe_http.py         # constrained DNS and connection policy
    worker.py            # persisted work claims and provider budgets
    webhook.py           # outbox attempts and retry
    db.py                # SQL operations and transactions
  migrations/
  tests/
frontend/
  src/                   # intake, batch progress, dashboard, trace, settings
README.md
DECISIONS.md
```

## 3. End-to-end flow

1. Validate JSON or each CSV record. In Phase 2, insert a submission and atomically get or create the canonical lead in a queued state. Attach duplicates to the existing lead and record the source and duplicate event.
2. A worker claims the job, obtains Gemini quota, validates and grounds the result, then persists extraction and the stage trace. Run live enrichment and record each outcome. Evaluate the ordered routing rules and record their inputs and reason.
3. In one transaction finalize triage, update row progress and create an outbox item if qualified. Single ingest waits for initial triage and returns the PDF envelope. Batch requests return promptly with a progress URL. Webhook completion runs independently.
4. The dashboard polls persisted data while work is active. Review writes preserve the initial pipeline snapshot. Approving a review creates an outbox item in the same transaction.

Single intake and CSV use the same HTTP-independent pipeline and durable PostgreSQL queue. PostgreSQL is required for readiness and accepted submissions. The API returns a sanitized 503 if storage is unavailable. The outbox worker runs in the same FastAPI process as the lead worker.

## 4. Database contract

Use six core tables and one quota ledger. Use UUID keys, UTC `timestamptz`, explicit status checks and foreign keys, and JSONB for payloads and external outputs. Keep network I/O outside DB transactions. Index lead status/finalized time, batch row sequence, trace lead/sequence, and processing/delivery state and eligibility times.

| Table | Fields and key constraints |
| --- | --- |
| `leads` | id, unique fingerprint, original source and raw text, created/finalized times, initial/current status and reason, optimistic version, immutable initial extraction/enrichment JSONB and current JSONB snapshots. Processing lives on the same row via state, stage checkpoint, lease expiry, claim token, eligibility time and recovery count. Triage status is absent until finalized. |
| `submissions` | id, lead id if accepted, batch id if applicable, row number, source, optional external id, validation/duplicate outcome, error code, received time. Unique batch id and row number. Canonical raw text stays with the lead, with each distinct accepted input retained on its submission if normalization changes it. Store only bounded, sanitized diagnostics for invalid rows. |
| `batches` | id, received time, total rows, state and completion time. Derive per-state counts from submissions to avoid mismatched counters. |
| `trace_events` | ordered event id, lead id and optional submission id, stage, outcome, safe JSONB metadata, start and finish times, measured duration. Append extraction/enrichment evidence and review events with action, prior and resulting version, changed fields, reason and anonymous actor. Commit review events with the lead update. |
| `webhook_settings` | version, enabled state, protected URL, redacted origin for UI, updated time. Keep full URL in a server-only DB schema and redact path/query from output and logs. |
| `webhook_deliveries` | unique lead id, immutable qualified payload snapshot, destination version, stable event id, state, next eligible time, lease and claim token. Keep attempt records as JSONB on the delivery row. Use a row lock and claim token to assign the next attempt number and update active attempts atomically. Each records destination version, outcomes, HTTP status, redacted error and timings. |
| `provider_usage` | provider project/time window key, reserved requests and input token estimate. Keep a separate ledger because each atomic reservation applies across leads and needs to survive restarts. |

## 5. API contracts

JSON uses UTF-8 and UUID strings. Errors use `{"error":{"code":"invalid_raw_text","message":"raw_text must be a non-empty string","field":"raw_text"}}`. Return HTTP 400 for missing, blank, null or non-string raw_text, invalid source, malformed JSON or invalid CSV headers. Use 413 for size caps, 404 for unknown resources, 409 for stale reviews or ineligible retry, 422 for semantic review validation, 429 with Retry-After for abuse limits, and 503 for unavailable storage or an ingest wait deadline. An ingest deadline response includes the persisted lead id when available. A repeat proceeds against the same record.

### Single ingest and extracted schema

`POST /api/ingest` accepts `{"source":"email","raw_text":"I'm Mira from Example Studio. Can you quote an integration? Email mira@example.com.","external_id":"demo-1"}`. Source is one of `email`, `form`, `dm`, `transcript`. External id is optional.

Phase 1 returns 201 for each processed call. With Phase 2 deduplication, first completed intake returns 201 and an existing completed intake returns 200. An in-flight duplicate waits within the same deadline. Both return the immutable initial decision, so the PDF's response continues to have three statuses even after review. The detail endpoint has the current state. Response illustration:

```json
{
  "lead_id": "00000000-0000-4000-8000-000000000001",
  "status": "NEEDS_REVIEW",
  "extracted": {
    "contact_name": "Mira",
    "email": "mira@example.com",
    "company_name": "Example Studio",
    "company_domain": "example.com",
    "intent": "SALES",
    "urgency": "LOW",
    "budget": null,
    "summary": "Requests a quote for an integration.",
    "confidence_score": 0.82,
    "missing_fields": ["budget"]
  },
  "enrichment": {
    "domain_valid": false,
    "is_free_email": false,
    "website_live": false,
    "website_status_code": null,
    "website_title": null,
    "enrichment_errors": ["EMAIL_NULL_MX", "WEBSITE_TIMEOUT"]
  },
  "routing_reason": "No company verification passed."
}
```

Every extracted key shown above is required in every ingest response. Contact name, email, company name, company domain and budget are nullable strings. Intent is SALES, PARTNERSHIP, SUPPORT, SPAM or UNKNOWN. Urgency is HIGH, MEDIUM or LOW, with LOW the conservative default when unstated. Summary is a bounded nonempty string. Confidence is a finite JSON number in [0,1]. Missing fields is an array of the nullable field names whose values are null, in schema order. Validate strictly with no coercion and no extra keys. On exhausted extraction failure return NEEDS_REVIEW and a schema-valid fallback with all nullable fields null, UNKNOWN intent, LOW urgency, a safe summary, every nullable field in missing_fields and confidence score 0.0. The reason and trace identify this score as a fallback sentinel. Enrichment booleans are true only on positive evidence and use false when no positive evidence exists. The trace distinguishes skipped, failed, known negative and inconclusive. Website status is null when no terminal HTTP response exists. Health checks both PostgreSQL connectivity and the applied schema.

### Dashboard and operations

| Endpoint | Request and result |
| --- | --- |
| `POST /api/batches` | Multipart field `file` with UTF-8 CSV. 202 `{"batch_id":"UUID","state":"queued","total_rows":3}`. Persist the rows before acknowledging. |
| `GET /api/batches/{id}` | 200 `{"batch_id":"UUID","state":"running","total_rows":3,"counts":{"queued":1,"running":0,"processed":1,"duplicate":0,"failed":1},"rows":[{"row":3,"state":"failed","lead_id":null,"error_code":"invalid_source"}]}`. State is queued, running or complete. Rows are ordered by logical CSV record number, header is row 1. |
| `GET /api/leads?status=NEEDS_REVIEW&limit=25&offset=0` | 200 `{"items":[{"lead_id":"UUID","status":"NEEDS_REVIEW","source":"dm","version":1,"webhook_status":"NOT_APPLICABLE"}],"total":1}`. Omit status for All. Sort newest first with UUID tie-breaker. |
| `GET /api/leads/stats` | 200 with `total` and per-status `counts` from persisted, finalized leads. |
| `GET /api/leads/{id}` | 200 with `lead_id`, `version`, `status`, `routing_reason`, `source`, `raw_text`, `created_at`, `initial` (original triage envelope), `extracted` (current revision), `enrichment` (current verification plus attempted revision), `submissions`, `trace`, `reviews`, and `delivery` (state, event ID, attempts). Trace events have stage, outcome, timestamps, measured milliseconds and safe details. |
| `POST /api/leads/{id}/review` | `{"version":1,"action":"approve","edits":{"email":"mira@example.com"},"reason":"Confirmed from supplied context."}`. Actions are `approve`, `reject`, `save`. 200 `{"lead_id":"UUID","status":"APPROVED","version":2,"webhook_status":"PENDING"}`. |
| `GET /api/settings/webhook` | 200 `{"enabled":true,"destination_origin":"https://receiver.example","version":2}`. |
| `PUT /api/settings/webhook` | `{"url":"https://receiver.example/incoming"}` or `{"url":null}` to disable. 200 with redacted settings. No request to the destination is sent by a settings change. |
| `POST /api/leads/{id}/webhook/retry` | 202 `{"lead_id":"UUID","webhook_status":"PENDING"}`. A concurrent repeat of an already queued retry returns its existing state. |
| `GET /api/leads/export.csv?status=NEEDS_REVIEW` | 200 attachment `text/csv` with all rows matching the active filter, across dashboard pages. Use the same filter/sort logic. Include identity, source, current fields, lead status, reason, webhook status and timestamps. Encode untrusted cells safely. |
| `GET /api/health` | 200 `{"status":"ok"}` with a lightweight DB readiness check, or 503 if unavailable. No provider requests. |

## 6. Deterministic routing

Run rules top to bottom and apply the first match. Persist every predicate as true, false or unknown with the matched rule, supporting evidence and ruleset version. A usable, syntactically valid grounded email satisfies contact presence because the schema has no phone or other address field. A name or company URL alone provides no direct contact. `verified_business_email` requires a supported non-free email with valid MX. Website evidence must correspond to an inferred company domain supported by the input or inferred from the same non-free email. Use a conservative host comparison allowing equality, subdomains of the same evidenced host and an ordinary `www.` alias. Unrelated explicit website and email hosts are a review signal. Live website means a safe successful terminal 2xx HTTP response.

| Order | Condition | Result |
| --- | --- | --- |
| 1 | Clearly non-actionable gibberish by a narrow deterministic test | REJECTED |
| 2 | Extraction unusable or unavailable | NEEDS_REVIEW |
| 3 | Verification is safety-blocked, the contact uses free email, or verification conflicts | NEEDS_REVIEW |
| 4 | Grounded classification indicates SPAM or UNKNOWN with explicit evidence of no actionable request | REJECTED |
| 5 | SUPPORT, uncertain intent, or contradictory evidence of actionability | NEEDS_REVIEW |
| 6 | SALES or PARTNERSHIP, and confidence below 0.75 or no usable email | NEEDS_REVIEW |
| 7 | Non-free business MX verified, with website verified, skipped or timed out | AUTO_QUALIFIED |
| 8 | Aligned website verified with email verification inconclusive due to timeout | AUTO_QUALIFIED |
| 9 | Any remaining case, including definitive negative or failed checks without a qualifying path | NEEDS_REVIEW |

The gibberish precheck handles punctuation-only and obvious repeated-character inputs. It skips provider work and returns the same schema-valid extraction placeholder with a trace that identifies the precheck. A clear-negative decision needs an exact supporting excerpt. Support can be actionable and remains a review case. A website timeout with independently verified business MX can qualify when all other gates pass. An aligned live website can qualify when DNS merely times out and there is no contradicting result. A non-timeout website failure without positive website evidence goes to review. Explicitly unrelated email and website hosts, a redirect to an unrelated hostname, and confirmed negative MX with a live site are verification conflicts. Manual approve/reject is available only from NEEDS_REVIEW and takes priority for the current status.

## 7. Deduplication, batch and recovery

Normalize document line endings and Unicode NFC, trim edges, collapse whitespace sequences and hash UTF-8 with SHA-256 across all sources. Preserve case and punctuation to avoid merging more distinct conversations. Exclude source and external_id from the fingerprint. The unique insert and conflict lookup occur in one DB transaction with the submission. Only the winning insert creates a job. Duplicates link to the lead and never initiate another LLM run or webhook. This is an exact normalized-content policy. It can merge independent identical messages and will miss paraphrases.

Accept up to 50 data rows, 512 KiB, 4,000 characters per lead, 128 characters per external id, and a bounded number of columns. Handle UTF-8 BOM, quoting and embedded line breaks. Require unique source/raw_text headers, allow external_id and reject unknown headers. Isolate wrong column count, invalid source and invalid text when row boundaries are known. Reject unrecoverable encoding or CSV quoting with a clear file-level error before writes, since a lost record boundary cannot be trusted. Persist rows and jobs, then show queued/running/processed/duplicate/failed independently of triage. A processed fallback lead can be NEEDS_REVIEW. If a duplicate references a pending lead, show that canonical lead's processing state as well.

Use two lead slots and two shared DNS/HTTP operation slots initially. Prefer interactive work on three of every four claim attempts, and prefer batch work on the fourth. Enforce rolling Gemini RPM and estimated input TPM, plus daily requests in Pacific time. Serialize quota reservations in PostgreSQL and count retries before sending them. Meter input conservatively from UTF-8 payload sizes, with fixed headroom. Enforce spacing between reservations as well as the rolling limits. Configure ceilings below the project's active AI Studio limits. Defer jobs that cannot reserve their first request and expose the reason in batch progress. If the next window exceeds the wait allowance, finalize the lead for review with an explicit quota reason. Short retry waits can use a worker slot. A long provider Retry-After makes the active lead fall back and sets a shared cooldown that defers other queued work. DNS and HTTP use separate coordination from Gemini, with shared concurrency and the existing deadlines. A 50-row upload is accepted even if project quota prevents every row from calling Gemini.

Leases and claim tokens prevent stale workers from committing results. Save extraction and its trace together before enrichment so a reclaimed job can resume from that checkpoint. On startup and during polling, resume queued work and reclaim expired leases. Two recovery attempts are allowed after the original claim. An interrupted provider call before the checkpoint may consume a second call, and enrichment can repeat after an interruption. Free-host sleep pauses processing until the next wake. Phase 3 must handle ambiguous deliveries separately because a receiver can accept a POST before the worker records success.

### Local database and test commands

Set `DATABASE_URL` in the root `.env` to the PostgreSQL connection string and `DATABASE_SSL_ROOT_CERT` to a trusted PEM path if required. The default CA source is system trust. The app enforces `verify-full` and defaults to the private `leadops` schema. Run migrations with a database role allowed to create and update that schema, then configure the backend with its restricted runtime connection. For a dedicated runtime role, grant schema usage, table SELECT/INSERT/UPDATE, and identity sequence usage in the application schema.

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
.\.venv\Scripts\python.exe -m backend.app.migrate
npm ci --prefix frontend
npm run --prefix frontend build
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --loop backend.app.runtime:uvicorn_loop --host 127.0.0.1 --port 8000
.\.venv\Scripts\python.exe -m pytest -q backend\tests
```

To enable real PostgreSQL tests, set `LEADOPS_TEST_DATABASE_URL` and, if needed, `LEADOPS_TEST_DATABASE_SSL_ROOT_CERT` for an isolated test database with schema-creation privileges. Tests create and remove only randomly named LeadOps test schemas. The app's `DATABASE_URL` is never substituted for the test URL.

The production frontend is served at `http://127.0.0.1:8000/`, and Swagger is available at `http://127.0.0.1:8000/docs`. For frontend development, run `npm run --prefix frontend dev` in a separate terminal. Vite serves the UI on port 5173 and proxies relative `/api` requests to port 8000 by default. Set `LEADOPS_DEV_BACKEND` to override the development proxy. Set `PUBLIC_APP_ORIGIN` to the actual public application origin when deploying, so the worker blocks direct self-destinations.

## 8. Extraction and reliability

Use Gemini 3.1 Flash-Lite as the proposed configurable model. Keep system instructions separate from the user data and disable tools, browsing and grounding. Request structured JSON with typed required fields plus internal evidence excerpts and actionability metadata. Keep the PDF schema exact when serializing the public `extracted` object. Use deterministic validation of source spans for email, name, budget, company and explicit domains, allowing only documented normalization. Accept a derived domain only from a grounded non-free email. Remove unsupported nullable values and recompute missing fields. Require supported intent/actionability evidence and request a short faithful summary. Unreliable evidence sends the lead to review. Exact spans reduce hallucinations but do not prove facts or validate all summary semantics.

Parse JSON, validate strict Pydantic models and enforce lengths, enums, email/domain syntax, grounding and finite confidence. Name, company and budget are grounded using casing, Unicode NFC and collapsed whitespace with text boundaries. Email requires a whole address token, preserving local-part case and normalizing the domain. Website hostnames allow ordinary DNS/IDNA normalization and inference only from a grounded non-free email. At most two calls per pipeline run, with one quota-checked retry for malformed output, missing keys, timeout, 429 or transient 5xx. Per-call time is at most 8 seconds. A Retry-After longer than the 2-second inline retry budget causes review for the active lead and pauses other jobs through the ledger. The interactive response waits up to 30 seconds. Configuration or auth failures skip retries. Trace the model, schema result, attempts, retry timings, grounding and measured latency. Preserve original text on failure and skip enrichment if there is no validated extraction. A model score is uncalibrated. The fallback's 0.0 is identified separately as a sentinel.

## 9. Live enrichment

Resolve email domain A/AAAA and MX records with bounded dnspython timeouts. Domain verification requires usable MX evidence and valid mail-exchange DNS resolution. Record NXDOMAIN, missing MX, null MX, transient failures and superseded checks separately. A host without MX is unverified under this demo policy, even where implicit mail routing may be possible. Match a small versioned free-provider domain set using normalized exact domains. DNS answers and site responses are always live in the running app.

Check the grounded company hostname with a safe HTTPS GET, following at most two independently vetted HTTP(S) redirects. Phase 1 starts with HTTPS and has no separate HTTP fallback after connection or TLS failure. Apply a 5-second wall-clock budget to DNS, redirects, response and title extraction, stream at most 64 KiB, and parse a bounded plain-text title with BeautifulSoup. Capture the terminal HTTP status even if the title cannot be read. Trace each check and distinguish unreachable, HTTP-rejected, safety-blocked, skipped and verified. These checks measure domain or website reachability. Mailbox existence and company legitimacy remain unverified.

## 10. Human review and outbound delivery

Show raw input next to original and current structured data. Save valid edits as a new revision and recompute missing fields. A reason is required for approvals, rejections, and edits to identity or contact fields. Keep original model confidence immutable and visible as initial model metadata. If extraction failed, allow a reviewer to supply intent, urgency, summary and nullable fields using the same validation. Preserve the fallback sentinel and its provenance. Recheck changed email or company domains under the bounded enrichment policy. Approval saves the reviewed record, audit trail and outbox in one transaction. The optimistic version check rejects stale writes and repeated terminal actions.

The dashboard settings field accepts public HTTP(S) destination URLs subject to the safety policy. UI reads return the origin only. When qualified, snapshot the destination version, create one logical delivery, and queue automatically. Without a destination, show `NOT_CONFIGURED` and allow manual retry after setup. The worker POSTs the PDF-shaped structured lead JSON with a stable `Idempotency-Key`. The payload contains the lead ID, qualified status, extracted fields, enrichment and routing reason. Any 2xx is DELIVERED. A non-2xx response records failure, and a timeout or interrupted attempt without a known response can be UNKNOWN. A manual retry creates a new attempt under the same logical key using the active destination. Changing or disabling settings pauses pending sends but an already claimed send may finish. Check status and lease under lock to prevent concurrent sends. A receiver can accept a POST before the worker records its response, so exactly-once behavior requires receiver cooperation. Slack and Discord may require a provider-specific adapter for this JSON payload.

## 11. Security and input hardening

- Keep keys and database credentials in backend environment secrets. Use server-only DB schemas and limited roles, verified TLS, parameterized SQL, strict input envelopes, and deliberate CORS origins for local development or a split deployment. Avoid rendering HTML from leads or external responses.
- Stream and cap incoming request bytes, enforce string/column/row limits, bound processing time, and cap accepted work as well as request rate. Apply per-IP and global limits to ingestion, batch rows, review, settings, retry, reads and export. Trust forwarded client IP only through the verified host proxy boundary. Persist provider quota and enforce a global pending-job ceiling. Use 429 with retry guidance when caps are reached.
- Use one shared safe client for both public egress paths. Canonicalize hosts once, accept only HTTP(S) on the usual ports, and reject userinfo, fragments, noncanonical IP literals, internal names and malformed URLs. Resolve all A/AAAA answers via a controlled resolver. Reject the target if any answer is non-public, including loopback, private, CGNAT, link-local, multicast, reserved and metadata ranges, and normalize IPv4-mapped IPv6 before classification. Pin the validated IP to the actual connection, preserve the original Host and TLS SNI/certificate validation, and verify the connected peer. Disable ambient proxies. Reapply policy and pinning for every allowed redirect and each subsequent retry. Webhook redirects are disabled. Include a test for changed DNS answers between validation and connection. Fail closed if safe pinning cannot be established.
- Bound DNS, network reads and response bytes, use no ambient cookies or credentials, reject compressed website responses or cap decompressed bytes, and never store response bodies or opaque provider exception dumps. Only send structured demo fields to active webhook destinations. Rate-limit delivery and block direct calls to LeadOps's own hostname to avoid loops.
- Encode CSV with a standard writer and neutralize values whose initial significant character can trigger formulas (`=`, `+`, `-`, `@`), including leading whitespace and tab/CR/LF cases. Keep original values in storage. Escape all trace content in UI.
- Public settings and write controls are intentionally open. Anyone can view, edit or approve demo records, change the receiver, or exhaust capacity. Rate limits and redaction reduce impact. Use conspicuously labeled synthetic-only data and avoid exposing real customer data or privileged webhook destinations. Gemini's free tier may use content to improve its products. [Gemini pricing](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite)

## 12. Frontend and trace

Open directly on intake and dashboard without a login screen. Provide four source choices, three clickable synthetic presets (sales, incomplete/free email, spam), CSV upload guidance, batch progress and row errors, five dashboard filters (All, Auto-Qualified, Needs Review, Approved, Rejected), export, review actions, and webhook settings with retry on failure. Separate qualification and delivery badges. Preserve selection across refresh through URL filters and persisted lead IDs. Show loading, empty, error and cold-start states.

The detail view opens an expandable, ordered trace with original text, input validation, duplicate submissions, provider attempt outcomes, schema checks, extracted fields, confidence and missing fields, DNS and MX evidence, website status/title, errors, all routing conditions and chosen reason, anonymous review changes, and outbound attempts and retry state. Use actual UTC stage timestamps and monotonic elapsed time. A skipped step has an explicit reason. A failed step has a bounded public error code. Rejected requests without a lead surface the validation error directly or on their batch row.

## 13. Deployment feasibility

Public documentation checked 1 December 2026. Account access, actual quotas, provider calls and live egress are pending.

| Service | Free tier evidence and setup gate |
| --- | --- |
| Google AI Studio / Gemini | Create a Google project and server API key. Standard Gemini 3.1 Flash-Lite input/output are listed free and structured outputs are supported. Confirm account/region eligibility and healthy zero-paid usage, allowed model, active RPM/TPM/RPD and a live structured request. Quotas apply to the project and vary by model. Configure limits before opening the demo. [Pricing](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite) · [Model](https://aistudio.google.com/docs/models/gemini-3.1-flash-lite) · [Rate limits](https://aistudio.google.com/docs/rate-limits) |
| Supabase | Free project, DB password, migration credentials, server-only app connection string and appropriate TLS CA. Published free database quota is 500 MB and projects may pause after one week of inactivity. Prefer the IPv4-compatible session pooler on port 5432 when direct DB connectivity requires unavailable IPv6. Verify TLS and actual connection cap, use a pool of at most three app connections, and verify hosted readiness. [Free plan](https://supabase.com/pricing) · [Database connections](https://supabase.com/docs/guides/database/connecting-to-postgres) |
| Render | Free web service and GitHub authorisation. Free services sleep after 15 minutes, can take about one minute to wake, have an ephemeral disk, and share 750 free instance-hours per workspace/month. Build UI then backend in one service, bind to `0.0.0.0:$PORT` with one process, and route API before static fallback. Verify build/runtime versions, remaining build and bandwidth allocations, and live outbound DNS, HTTP/TLS, Gemini and DB connections. Set spending controls or keep paid resources disabled. [Free service limits](https://render.com/docs/free) · [Web service setup](https://render.com/docs/web-services) |
| GitHub and test receiver | GitHub Free supports public repositories. Initialize Git before implementation and commit real milestones. Arrange a controlled public HTTP(S) receiver that accepts arbitrary JSON for a success/failure/retry smoke test. If using a third-party inbox, confirm its current free tier, status controls and retention first. A receiver account is unnecessary if an evaluator already provides an endpoint. [GitHub Free](https://docs.github.com/en/get-started/learning-about-github/githubs-plans) |

Use versioned migrations against Supabase before the authorized deployment. Test cold and warm paths from a clean browser and direct curl. Keep the public URL and DB available throughout evaluation. Verify the public application rate cap permits a 50-row upload, the DB/app role boundary, egress pinning, provider credentials and a real receiver before declaring deployment ready. Publish both URLs, a working curl in README, and a maximum one-page DECISIONS.md covering all four decisions, one real fixed bug/failure mode and two-week hardening priorities.

## 14. Acceptance and testing matrix

Each leaf requirement is mapped to an observable acceptance check in [TRACEABILITY.md](TRACEABILITY.md). Run relevant checks after each milestone and record actual outcomes in [PROGRESS.md](PROGRESS.md).

| Level | Essential checks |
| --- | --- |
| Pytest unit | Strict schemas and raw_text 400 mapping, grounding and null recomputation, enum/score limits, all routing rows and 0.75 boundary, dedup normalization, CSV parser and spreadsheet-safe encoding, network policy and retry classification. |
| Pytest integration | FastAPI envelope and statuses, replay after review, concurrent intake winner on real test PostgreSQL, cross-source duplicate rows, 25–50 row fixture with partial failures and pacing, recovery of a checkpoint after restart, stale review writes and outbox uniqueness, failed retry and unknown send behavior, redacted settings. Mock provider DNS/HTTP/LLM only in identified tests. |
| Browser manual | All three presets and sources, row progress after reload, filtering and CSV export across pages, editable review with original snapshot, readable trace, destination settings, retry and clean-session access. |
| Live smoke | Real Gemini request and live DNS/MX/HTTP outcomes, inbound curl without cookies, real outbound delivery then failure/retry, restart persistence and recovery, public URL cold/warm behavior. Cover clean, missing, malformed, spam, duplicate, dead-domain, adversarial and timeout inputs. |

## 15. Limitations and delivery priorities

The window ending December 3 EOD (Asia/Kolkata) leaves roughly 4–6 hands-on hours across December 1–3, depending on time remaining today. The full mandatory scope is at risk even with a small single-service design. First establish a working persisted ingest-to-trace path and verify provider connectivity, then batch/review/outbox, then deployment verification. Prefer basic dashboard controls and a legible expandable trace over decorative UI. DNS is a domain hint, model confidence is uncalibrated, and webhook delivery can be ambiguous. Single-instance hosting and anonymous access constrain throughput and assurance. Record gaps truthfully and keep deployment subject to the user's approval.
