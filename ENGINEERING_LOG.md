# LeadOps engineering log

## 1 December 2026 · Phase 0

Read all five pages of PS.pdf. The workspace contained the PDF and a local virtual environment. Git reported that the directory was outside a repository. No application implementation or application tests existed. The PDF reader was installed into a temporary directory for inspection and did not become a project dependency.

| Decision | Reason and trade-off |
| --- | --- |
| Keep the proposed stack with one Render service for UI and API | One deploy and one public origin reduce setup time. Supabase provides persistence beyond the lifetime of the free service. Cold start affects the entire demo. |
| Use Postgres for jobs, audit and outbound delivery | A transaction can save a decision and queue its webhook together. One worker is sufficient for the demo. A free-host sleep pauses processing. |
| Hash normalized content and enforce uniqueness in Postgres | All channels share the same guard, including simultaneous submissions. Text that is identical after normalization is treated as one lead. |
| Use evidence-grounded Gemini extraction followed by backend routing | The provider handles messy language while the backend owns the rules. Model confidence is an estimate and ambiguous or unavailable evidence can require review. |
| Treat free email, safety blocks and conflicting positive/negative evidence as review cases | The PDF's website-or-email rule remains meaningful when one result is inconclusive and the other verifies. Conservative overrides are visible in the trace. |
| Record a null extraction on exhausted provider failure | The lead remains reviewable and the app avoids inventing a score or urgency. Successful extraction retains the exact PDF object. |
| Share an outbound safety policy between enrichment and webhooks | Both contact servers based on untrusted input. Pinning verified public IPs, controlling redirects and bounding reads add implementation work and are release acceptance criteria. |
| Keep anonymous review/settings and use synthetic demo data | Evaluators need immediate access. Application-level rate limits and redaction mitigate abuse but anonymous users can still mutate shared demo state and consume quota. |

Published free-tier and connection evidence is recorded in SPEC.md. Live credentials, project-specific quotas and hosted network access remain unverified.

## 1 December 2026 · Phase 1

| Decision | Reason and trade-off |
| --- | --- |
| Use six planned core PostgreSQL tables plus a quota ledger | Inline processing claims and checkpoints on leads, keep extraction/enrichment snapshots in JSONB, store review history in trace events, and append webhook attempts under the delivery row lock. A separate quota ledger enforces project-wide reservations across restarts. |
| Always return the extracted object | A fallback keeps the PDF keys and nullable fields, with UNKNOWN, LOW, a safe summary and 0.0. The reason and trace identify 0.0 as a fallback sentinel. |
| Prioritize safety blocks, free email and conflicting verification | These cases reach review before auto-qualification, and an independent verified business MX can qualify when a website simply times out. A timed-out email check can similarly leave aligned website proof available. Definitive negative or misaligned evidence goes to review. |
| Use HTTPCore's public backend interface to pin outgoing TCP connections | Connect to reviewed numeric addresses, check the peer, and let the HTTP library preserve the URL hostname for Host and verified TLS. Every website redirect is independently vetted. The client disallows redirects for POST. |
| Retain recent results in development memory | Keep original text and trace together for local verification. The 100-record rolling buffer is cleared by a process restart and will be superseded by persistent storage. |

**Observed bug and fix.** The redirect regression failed because HTTPCore preserved response header casing and the code looked for lowercase `location`. The resulting 302 returned before the target was inspected. Normalize header names before reading them. The focused suite passed afterward, including the test that repeats DNS resolution on a redirect and blocks a subsequent non-public answer. A compressed-content test also checks case-insensitive response headers.

**Executed verification.** The final Pytest run passed 102 tests and `pip check` found no broken requirements. A real local Uvicorn smoke returned 200 from health and 201 with NEEDS_REVIEW from no-key ingest. Live enrichment verified Gmail DNS and MX and retrieved HTTPS 200 with the title “Internet Assigned Numbers Authority” from www.iana.org. The live Gemini check remains pending because no key was configured.

Use this log for the final one-page DECISIONS.md, including the four PDF decisions, a genuine fixed issue and two-week hardening priorities.

## 2 December 2026 · Phase 1 live verification attempt

The application loaded the configured model `gemini-3.1-flash-lite`. The saved workspace `.env` existed but contained no readable `GEMINI_API_KEY` entry, and the process environment also had no key. No credential values were printed. Gemini received zero requests, so model access and project quota remain unverified.

A real loopback Uvicorn server returned 200 from health. The synthetic business sales inquiry, incomplete Gmail inquiry and spam message each returned 201 with NEEDS_REVIEW and reason `GEMINI_KEY_MISSING`. All three extraction objects contained UNKNOWN intent, LOW urgency, 0.0 fallback confidence and the five nullable fields listed as missing. The traces matched their HTTP responses and preserved the original text. Each showed zero Gemini attempts, skipped schema validation and enrichment, and the `EXTRACTION_FALLBACK` rule. The run exercised the missing-key branch.

Separate live probes of the enrichment component verified MX for python.org and gmail.com, flagged Gmail as a free provider, and obtained HTTPS 200 and the title “Welcome to Python.org.” The Gmail probe had no company website to check. These probes used synthetic inputs and ran outside the HTTP intake pipeline.

The complete automated suite passed again with 102 tests. The smoke server was stopped after testing, and captured application and HTTP logs passed the credential scan. Git ignored `.env`. The missing saved credential blocked the live provider check before any provider response could be inspected.

## 2 December 2026 · Phase 1 live verification after key setup

FastAPI loaded the key and matched it against the saved workspace `.env` without printing either value. The real loopback server returned health 200. Live `gemini-3.1-flash-lite` returned structured responses for all three cases across runs. Each successful extraction passed schema validation and grounding. Each intake returned HTTP 201, and the in-process trace matched the response and preserved the original input.

| Synthetic case | Structured extraction and enrichment | Routing observed |
| --- | --- | --- |
| Business sales | SALES, LOW urgency on the fixed-build replay, $7,500, confidence 1.0 and no missing fields. Verified python.org MX and followed HTTPS 301 to www.python.org 200, titled “Welcome to Python.org.” | AUTO_QUALIFIED via VERIFIED_BUSINESS_EMAIL |
| Incomplete Gmail | SALES, LOW urgency, confidence 0.90 on the fixed build. Missing contact name, company name, company domain and budget. Gmail MX verified and the free-provider flag was set. Website check skipped. | NEEDS_REVIEW via FREE_EMAIL |
| Obvious spam | SPAM, HIGH urgency, confidence 1.0 on the fixed build. All five nullable fields missing. Email and website checks skipped. | REJECTED via SPAM |

The traces also recorded intermittent Gemini 503s, timeouts and safe NEEDS_REVIEW fallbacks after both attempts were exhausted. The eight-second app setting initially allowed HTTPX's default five-second inactivity timeout to cut off requests early. The adapter now passes the configured value to HTTPX explicitly and retains the outer wall-clock deadline. The regression verifies the options sent to the HTTP transport. One successful Gmail attempt after the fix took 6.64 seconds, beyond the previous default cutoff.

All 102 automated tests passed after the fix. The smoke servers stopped and captured HTTP and application logs passed the credential scan. The Gemini API accepted the tested requests and returned no observed HTTP 429. The project's billing tier and exact quota allocations are visible in AI Studio and remain unverified by the smoke checks.

## 2 December 2026 · Phase 2 persistence and batch intake

- Six core tables in a private schema store leads, submissions, batch timestamps, traces and Phase 3 webhook structures. A seventh table stores quota. Migration bookkeeping is separate. A bounded Psycopg pool enforces hostname-verified TLS, and the API reports 503 if the database is unavailable.
- A database constraint on the normalized SHA-256 hash makes identical content share a canonical lead. Each source has its own audit row. This can combine independent identical messages. Paraphrases remain separate. A unique delivery key is reserved for one future logical delivery per lead.
- A bounded worker claims with row locks and a lease, then persists extraction and its attempts before enrichment. Expired leases can be recovered after restart. A stale token cannot commit. A crash before an extraction checkpoint can repeat a provider call. A sleeping service resumes processing when it wakes. Webhook dispatch and ambiguous delivery recovery belong to Phase 3.
- The quota row serializes shared rolling request and estimated input-token budgets and Pacific-day usage. Gemini retries consume the same budget. Retry-After becomes a persisted cooldown. Long waits defer other queued work and exhausted cases retain a reviewable result.

**Observed bugs and fixes.** The first database test failed during import because the pinned pool package does not export a generic `PoolError`. The implementation now handles the concrete exported pool exceptions. The next real connection test failed on the default Windows Proactor event loop. The migration runner and Uvicorn startup now select an event loop supported by Psycopg. Verified TLS was tested on the corrected runtime.

**Executed verification.** 133 tests passed, including the 102 Phase 1 regressions and eight real-database integration cases on isolated PostgreSQL 16.15 schemas over TLS. The 30-row batch used HTTP provider fixtures and measured peak concurrency of two, spacing between calls, and 25 processed, two duplicate and three invalid rows. Separate cases checked rolling RPM, input token and daily limits, persisted 429 cooldown, concurrent deduplication, stale-lease recovery and filtered export. A local Uvicorn smoke over loopback HTTP with TLS to PostgreSQL returned health 200, intake 201, duplicate 200 and CSV acceptance 202, then read one processed, one duplicate and one failed batch row.

Supabase credentials and the exact free Gemini allocations were unavailable. Hosted database verification and a new live-provider batch remain pending.

## 2 December 2026 · Phase 3 review, delivery and frontend

Review is a versioned update that preserves the immutable intake response. Changed contact domains are verified before the optimistic write. Approval and automatic qualification create an outbox record in the same transaction as the final lead state. Destination changes pause queued work, and manual retry uses the active version with the original event ID. Private address checks, DNS pinning and TLS verification are shared with enrichment. Outbound redirects are disabled.

**Observed bug and fix.** The browser initially reached intake, review and trace, then the lead list returned 500. The PostgreSQL JSON path used braces inside a Python f-string, which Python treated as an expression. Replaced it with JSON operators and extended the list regression to assert fallback-confidence provenance. The browser and full test suite passed afterward.

**Backend verification.** 140 automated tests passed against isolated local PostgreSQL 16.15 over TLS, including all 133 prior tests. Coverage included stale/concurrent review, immutable extraction, automatic and manual outbox creation, redaction, private targets, timeout ambiguity, destination changes, delivery claim recovery and the outbound HTTP header. The dependency check passed.

**Browser verification.** Frontend lint and Vite production build passed. Playwright launched headless Edge on the compiled frontend served by FastAPI. All three presets populated the form. Single intake, trace navigation, filter selection, review save, approval, webhook setup and retry, CSV upload/progress, filtered download and reload persistence passed. The dashboard fit a 390 px viewport without page-wide horizontal overflow. Production assets and Swagger returned 200, and an unknown API path returned 404. Browser testing used the actual database and backend, a webhook response fixture, and the no-key Gemini fallback.

**Real outbound verification.** In a separate isolated run, a synthetic approved lead produced a real HTTPS POST to HTTPBingo with response 503. After changing the test destination and using manual retry, the second POST returned 200. Both attempts and their durations were persisted under one event ID, and the lead stayed APPROVED.

Hosted Supabase, live Gemini batch, the broader Phase 4 audit, and deployment/submission checks remain pending.

## 2 December 2026 · Hosted Supabase verification

The saved URL loaded successfully and uses the Supabase session pooler on port 5432. The system CA store and the bundled public CA store rejected the certificate chain. The Supabase root CA passed hostname and chain verification with `verify-full`. A credential-free handshake confirmed TLS 1.3 on the application-to-pooler connection. The hosted PostgreSQL server reported version 17.12 and `pg_stat_ssl.ssl=false` for its backend session.

Both migrations applied to the hosted LeadOps schema. A second migration run applied zero changes. A three-second pool acquisition timed out while establishing and initializing a session. In the diagnostic run, a pooled connection became ready in 3.51 seconds with a ten-second limit. Verification used that limit and the Supabase CA via process environment overrides. Persist `DATABASE_SSL_ROOT_CERT` and `DATABASE_TIMEOUT_SECONDS=10` in the local environment for subsequent runs.

Both FastAPI lifespans returned HTTP 200 for database readiness. The first returned HTTP 201 for a marked synthetic intake. A fresh application and connection pool retrieved the same raw text, original response, submission and trace with HTTP 200. The single synthetic record remains in the hosted database. The smoke exercised an input that requires no Gemini call or webhook. Phase 4 remains awaiting authorization.

## 2 December 2026 · Final audit and release preparation

**Public abuse finding and fix.** The app bounded workers, queue depth, body bytes and provider use, but the planned per-peer and global public API throttles were missing. Added independent read/write budgets with HTTP 429 and Retry-After, plus browser response headers and no-store for API data. A regression confirms that a rejected submission never reaches intake. The Render command uses one process and transport peer addresses. Requests behind a shared ingress can share a peer budget. Counters reset on restart. A distributed actor can still consume demo capacity or change shared settings.

**Security review.** Inspected parameterized PostgreSQL queries, separation of system and user prompts, grounded extraction, webhook and certificate handling, pinned DNS connections, redirect limits, JSON/CSV capacity, and React text rendering. The suite exercised invalid inputs, private addresses, rebinding, redirects, quotas, webhook ambiguity, concurrency and spreadsheet injection. The real hosted schema grants no usage to Supabase's `anon` or `authenticated` roles. The saved connection is an owner login. Documented a limited runtime role for Render. The verified TLS connection covers the client-to-pooler leg.

The history scan covered 108 reachable blobs and found zero matches for the saved credentials, high-confidence key formats, or forbidden tracked paths. The production frontend bundle and staged changes were scanned separately. The npm production dependency audit reported zero vulnerabilities.

**Hosted verification.** Reused the saved DSN, Supabase CA, ten-second timeout and existing migrations. Direct intake returned 201, cross-channel replay returned 200, and CSV returned 202 with one duplicate and one invalid row. A fresh application and pool read the same approved lead, batch, trace and fixture webhook attempts (503 and 204). A temporary fixture destination was disabled afterward. One marked synthetic lead and its audit data remain. This targeted hosted run used the Gemini no-key fallback and test-only webhook responses. Phase 1's live Gemini and Phase 3's real HTTPS 503-to-200 retry remain separate evidence.

**Local release checks.** 142 Pytest cases passed on isolated TLS PostgreSQL. Dependency consistency, frontend lint, production build and the Headless Edge journey passed. The browser exercised business extraction and automatic delivery, review approval, manual retry, CSV partial failures and duplicates, filtering, export, refresh, and a 390 px layout. Gemini, enrichment and delivery were fixtures in this browser run. Routing predicates display yes, no, or unknown. Stage errors retain their own badges. Screenshots capture the running app and are labeled accordingly. `DECISIONS.md` rendered as one A4 page.

**Deployment.** Prepared one free native Render service with locked dependencies, one worker, a readiness endpoint, and the public Supabase root CA. The Blueprint passed Render's official JSON schema. Linux CPython wheels were available for the pinned Python requirements, and the frontend lock includes Linux x64 native bindings. The tracked CA matches the certificate used for hosted verification byte for byte. The owner applies future migrations from the operator machine before a deploy. Public publication and deployment await authorization. Live batch remains pending because the exact Gemini project tier and quota were unavailable.

## 2 December 2026 · Confirmed Gemini quotas and hosted CSV smoke

The project owner verified `gemini-3.1-flash-lite` on Google AI Studio's Free Tier with 15 requests per minute, 250,000 input tokens per minute and 500 requests per day. Set application ceilings of 12 requests per minute, 200,000 estimated input tokens per minute and 400 requests per day, with at most two concurrent CSV rows. Verified the local settings and matched the values in the environment template and Render Blueprint. Retained the saved Supabase CA, hostname-validated TLS and ten-second database connection timeout.

The local FastAPI server returned HTTP 200 for hosted database readiness and HTTP 202 for `POST /api/batches`. Batch `9aa35750-71f9-4953-9688-9f648e563ae8` persisted three processed rows, one duplicate and one invalid row. The verification used production provider and enrichment clients and fresh synthetic inputs. The hosted database had no configured webhook destination during the run.

| Synthetic case | Persisted outcome |
| --- | --- |
| Business sales inquiry | `AUTO_QUALIFIED` via `VERIFIED_BUSINESS_EMAIL`. Gemini returned schema-valid `SALES` with model confidence `1.0` on the second attempt. Only `budget` was missing. Email-domain MX passed and the `python.org` website returned HTTP 200 with title “Welcome to Python.org”. No enrichment errors. The trace contained 13 events. |
| Incomplete Gmail inquiry | `NEEDS_REVIEW` via `EXTRACTION_FALLBACK`. The first Gemini attempt returned `GEMINI_TRANSIENT_HTTP` and the retry ended with `GEMINI_TIMEOUT`. The trace preserved nine events and fallback confidence `0.0`. Enrichment did not run because structured extraction was unavailable. |
| Obvious spam | `NEEDS_REVIEW` via `EXTRACTION_FALLBACK` after two `GEMINI_TRANSIENT_HTTP` errors. The trace preserved nine events and fallback confidence `0.0`. Enrichment did not run because structured extraction was unavailable. |
| Duplicate inquiry | Linked to the canonical business lead. The detail retained two submission audit records for one extraction. |
| Invalid row | Failed independently with `invalid_source`. The remaining rows continued processing. |

Targeted batch `7852031f-2ab2-4288-9d74-bab9db25e5e8` used two fresh Gmail and spam inputs. Both again persisted as `NEEDS_REVIEW` with the same failure patterns and nine events each. For both fallback cases in both batches, intent was `UNKNOWN` and `missing_fields` contained `contact_name`, `email`, `company_name`, `company_domain` and `budget`. Successful Gmail classification and spam rejection through hosted CSV remain unverified. Phase 1 recorded both paths through live single intake.

Both uploads showed two rows running together. The five-row upload added six persisted quota reservations for six traced provider attempts. The targeted upload added four for four. The shortest measured gaps between Gemini attempt starts were 1.295 seconds and 1.258 seconds, respectively. Gemini returned zero HTTP 429s. Quota ceiling and backoff coverage came from automated regressions. The small live check verified reservation accounting and pacing without exhausting quota.

The full backend suite passed with 142 tests against isolated TLS PostgreSQL. The updated Blueprint passed Render schema validation. The local smoke server stopped and the marked synthetic evidence remains in hosted Supabase. The restricted hosted login still needs to be provisioned and verified using `deploy/database.md`. Publication and deployment remain pending.

## 3 December 2026 · Restricted Supabase login and Windows smoke runner

Created `leadops_app` through the saved owner connection with hostname-validated TLS. The role has SELECT, INSERT and UPDATE on the seven application tables, SELECT only on migration history, and usage on the trace identity sequence. The user set its password privately. The hosted restricted connection authenticated with `verify-full`. PostgreSQL denied DELETE, CREATE SCHEMA, CREATE ROLE and SET ROLE to the owner with SQLSTATE `42501`.

The first smoke stopped at HTTP 503 from `/api/health`, before intake. The Windows verification helper used FastAPI TestClient's default Proactor event loop. Psycopg rejected that loop when opening the asynchronous pool, even though its synchronous connection had succeeded. Reproduced the 503 and the explicit driver error against isolated PostgreSQL. Updated the private helper to use LeadOps' existing database event-loop factory for both app instances. No database grants, migrations, TLS settings or production startup code changed. The corrected helper returned health 200, intake 201 and detail 200 after restarting the app in the isolated TLS database with the documented restricted grants. The stored synthetic rejection had seven trace events. The full backend suite passed with 142 tests against isolated TLS PostgreSQL on `127.0.0.1`.

**Hosted rerun.** The corrected helper authenticated as `leadops_app` with `verify-full` and all four forbidden SQL probes returned `42501`. FastAPI readiness returned 200, ingest returned 201, and lead detail returned 200 in a second application instance using a fresh pool. The synthetic lead `aa3af194-1898-4d54-af47-fc4ce2ee5a0a` was rejected by `GIBBERISH`, with seven persisted events and delivery state `NOT_APPLICABLE`. This smoke exercised hosted database reads and writes without Gemini or outbound delivery. The final credential check scans Git history and index, tracked workspace files, the frontend build and workspace logs. Publication and deployment await authorization.

**Release credential verification.** A fresh `leadops_app` connection authenticated with the rotated credential and `verify-full`. The runtime role read migration readiness, and the four denied SQL probes again returned `42501`. The private scan compared both runtime credentials against Git history and index, 68 tracked workspace files, four compiled frontend files and one workspace log. It reported zero credential matches and zero private paths. Publication and deployment still await authorization.

**GitHub publication.** After authorization, pushed `main` to the empty public `SarthakKGP/LeadOps` repository. Unauthenticated GitHub API checks matched the initial published head `7b7a351`, all 68 file paths, modes and blob hashes, and all 23 incremental commits. The pre-publication credential and private-path scan passed. The Render Blueprint is published and awaits setup in the account dashboard.

**Windows Quick Tunnel startup.** On CPython 3.15.2 with Uvicorn 0.55.0, the custom loop entry point returned a factory function where `asyncio.Runner` expected an event loop. The initial `run_until_complete` attribute error was followed by a `close` attribute error during cleanup. The entry point now returns the existing Windows Selector event loop. The local tunnel launcher uses that same loop through `run_database` and waits for FastAPI health to return 200 before launching Cloudflare. An isolated restricted PostgreSQL test verified TLS, the startup order, frontend and Swagger responses, ingest 201, and persisted detail 200. The Cloudflare process was simulated in this startup-order test.

**Public submission smoke.** Render card verification prevented the Free deployment. The temporary Cloudflare Quick Tunnel returned HTTP 200 for the React frontend and assets, `/api/health`, `/docs` and `/openapi.json` without credentials. A fresh Edge session rendered the dashboard and loaded hosted lead data. Blank intake returned 400. Two fresh synthetic business inquiries returned 201 and their persisted details returned 200 with nine trace events each. Both used `gemini-3.1-flash-lite` and ultimately routed to `NEEDS_REVIEW` via `EXTRACTION_FALLBACK` after two `GEMINI_TRANSIENT_HTTP` failures each. Their `0.0` confidence was the fallback sentinel. Enrichment skipped both leads because structured extraction was unavailable. An independent run of LeadOps' same enrichment clients verified live `python.org` MX and HTTPS 200 with title “Welcome to Python.org”. The exact README curl replay returned 200 with the first inquiry's original response. `DECISIONS.md` remained 381 words and its A4 rendering contained one page. The tunnel and application stayed running throughout the checks.

## 5 December 2026 · FadeHost Free compatibility

FadeHost documents Python 3.13, 256 MB RAM, idle sleep and outbound PostgreSQL on TCP 5432. The build uses the existing dependency locks and can bootstrap SHA-256-pinned Node 26.13.0 when the Python environment lacks the configured Node toolchain. Verified the Linux x64 Node archive and resolved the full pinned backend to Linux x86-64 Python 3.13 wheels. The service uses the same single-worker startup as Render and serves the frontend and API from one origin.

The first Python 3.13 test run exposed an expired isolated localhost certificate. Renewed only that test fixture and reran with `verify-full`. All 143 backend tests passed. The local Windows Python 3.13 restricted-role smoke returned 200 for the dashboard, assets, readiness, Swagger and stored lead detail, and 201 for intake. Its process peaked at 83.5 MiB including the probe. A credential-free Python 3.13 handshake verified Supabase TLS 1.3 and the pooler hostname with the checked-in public CA. No Supabase permissions, Gemini budgets or application security controls changed.

The original Vite build peaked at 295.8 MiB on Windows, which put FadeHost's 256 MB limit at risk if the same cap applies during builds. Direct imports of the same Lucide icons and limiting Tailwind's scan to the frontend source reduced the build from 2,203 modules to 56 and the observed peak to 135.1 MiB. SVG markup matched for every import, and the compiled CSS was byte-identical to the verified demo. Frontend lint and the exact build command passed. The intended FadeHost `/api/health` returned 404 before deployment. Actual container egress, memory use and cold-start behavior remain to be checked in the deployed service.

**FadeHost production smoke.** Unauthenticated requests to `/`, `/api/health`, `/docs` and `/openapi.json` returned 200. A fresh Edge session rendered the dashboard and loaded lead data. Health responded in 1.15 seconds on the first probe without a controlled cold start. A fresh synthetic business inquiry returned 201, and an independent client retrieved the same response and ten trace events. `gemini-3.1-flash-lite` passed schema validation on the first attempt and classified it as `SALES` with confidence `1.0`. Grounding removed an unsupported budget value. Live `python.org` MX passed, HTTPS returned 200, and `VERIFIED_BUSINESS_EMAIL` routed the lead to `AUTO_QUALIFIED`. The webhook receiver was disabled and delivery stayed `NOT_CONFIGURED`.

The CSV upload returned 202. Its completed batch contained one duplicate linked to the existing business lead, one processed gibberish row rejected as expected, and one invalid row with `invalid_source`. A fresh client retrieved the batch, both canonical submissions, and the seven-event trace for the CSV lead. The exact README curl command returned 200 with the original decision for the sample persisted before migration. FadeHost Free idles and wakes on request. The smoke left the service running and exercised no outbound webhook delivery.
