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
