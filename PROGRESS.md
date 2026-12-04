# LeadOps development tracker

Updated 5 December 2026 (Asia/Kolkata). The public GitHub repository and temporary Cloudflare demo were verified for submission. FadeHost Free setup is prepared and its live deployment is pending.

| Phase | Status | Dependencies |
| --- | --- | --- |
| 0. Engineering specification | Complete | Local PS.pdf and published provider documentation |
| 1. Core backend pipeline | Implemented and verified locally with live Gemini | User confirmed the project’s Free Tier and quotas in Google AI Studio |
| 2. Persistence, deduplication and batch | Verified against local PostgreSQL and hosted Supabase, including live Gemini CSV processing | Fresh Gmail and spam rows reached review through fallback after repeated provider errors. Successful extraction for both was verified in Phase 1 single intake |
| 3. Human review, outbound webhook and frontend | Implemented and verified locally | Production build, isolated PostgreSQL, Playwright Edge and a public HTTPS receiver |
| 4. Security audit, testing and bug fixes | Complete locally | 142 backend tests, hosted persistence check, compiled-browser workflow |
| 5. Deployment, documentation and submission | GitHub and temporary public demo verified. FadeHost setup prepared | Verify FadeHost's build, runtime memory and public readiness after the dashboard deployment |

## Phase 0 · Engineering specification

- [x] Read all five pages of the local assignment.
- [x] Specify API, schema, routing precedence and pipeline design.
- [x] Map PDF requirements and submission checks to modules and acceptance checks.
- [x] Check published free-tier plans and record account-specific verification gates.
- [x] Add agent instructions, tracker, engineering log, ignore rules and placeholder environment template.

Acceptance is a written plan with the original PDF mapped, private inputs covered by ignore rules, and explicit verification gates. No application tests apply to this phase.

## Phase 1 · Core backend pipeline

- [x] Initialize Git on main and commit the genuine Phase 0 baseline. Verify secrets, PS.pdf, virtual environments and temporary files are ignored.
- [x] Implement the FastAPI intake contract, Swagger and health, plus a reusable Gemini extractor with grounding, bounded failure handling and trace events.
- [x] Implement pinned HTTP, real DNS/MX and website enrichment, and deterministic routing.
- [x] Execute Pytest (102 passed). Smoke-test local Uvicorn health and no-key ingest (200 and 201), and run live DNS/MX and HTTPS enrichment.
- [x] Replay three synthetic leads over real local HTTP on 2 December. All three returned 201 with the missing-key fallback, and their traces preserved the originals. The full suite passed again (102 tests).
- [x] After the key was saved, verify live `gemini-3.1-flash-lite` extraction and all three expected routing outcomes across real local HTTP attempts. Fix HTTPX's premature five-second timeout and rerun 102 tests successfully.
- [x] Record the user-confirmed Gemini Free Tier quotas of 15 RPM, 250,000 TPM and 500 RPD. Set application ceilings of 12 RPM, 200,000 TPM and 400 RPD with two concurrent CSV workers.

Local acceptance includes the PDF intake envelope and validation errors, honest fallback and measured trace, 0.75 threshold and routing precedence, plus connection-safety regression checks. The local process retains only the 100 most recent intake results and clears them on restart. Durable storage, quota accounting, deduplication and batch ingestion belong to Phase 2.

## Phase 2 · Persistence, deduplication and batch

- [x] Add versioned migrations, TLS-verified connection pooling, stage checkpoints, submission audit and restart recovery.
- [x] Enforce normalized SHA-256 uniqueness across channels and deduplicate concurrent and in-flight submissions.
- [x] Add CSV upload, persisted row progress, bounded workers, quota reservations, filtered retrieval and formula-safe export.
- [x] Run 133 tests with isolated local PostgreSQL and a separate real-loopback HTTP smoke. The 30-row fixture produced 25 processed, two duplicate and three failed rows.
- [x] Apply both versions to hosted Supabase and verify readiness and persistence across application lifespans. Use the Supabase CA and a ten-second connection timeout for this session pooler.
- [x] Run a live Gemini CSV batch on hosted Supabase. The five rows ended as three processed, one duplicate and one invalid. The business lead qualified after live DNS and HTTP. The Gmail and spam leads reached review through extraction fallback in the original batch and a two-row rerun. Both batches preserved traces and recorded one quota reservation per Gemini attempt with two concurrent rows observed.
- [ ] Verify successful Gmail and spam extraction specifically through hosted CSV when Gemini responds reliably. Phase 1 already verified both through single intake, and the hosted CSV run verified durable fallback for both.

## Phase 3 · Human review, webhook and frontend

- [x] Implement review versions, history and validated edits, including rechecked contact domains.
- [x] Implement redacted settings, transactional outbox creation, delivery claims, attempts and manual retry.
- [x] Build dashboard, intake and three presets, batch monitoring, lead inspection, settings, and expandable execution trace.
- [x] Run all 140 backend tests, frontend lint/build checks, and a headless Edge smoke on FastAPI's compiled frontend against isolated PostgreSQL.
- [x] Verify real HTTPS delivery and retry using synthetic data and a public testing receiver. The persisted attempt statuses were 503 and 200.

The browser check used a webhook response fixture and Gemini's missing-key fallback to conserve quota. Hosted Supabase readiness, persistence and live Gemini CSV processing were verified separately.

## Phase 4 · Security audit, testing and bug fixes

- [x] Audit request limits, SQL parameters, same-origin frontend requests, secret handling, destination redaction and browser rendering.
- [x] Add public per-peer/global API throttles and verify private-address, rebinding, redirect, formula and quota controls through regressions.
- [x] Pass 142 tests, frontend lint/build and compiled Edge smoke. Verify hosted deduplication, batch, review and delivery-history persistence with synthetic records and delivery fixtures.

Acceptance is evidence from executed checks covering the security controls and the PDF's edge cases. Record any unresolved gap before deployment.

## Phase 5 · Deployment, documentation and submission

- [x] Prepare one free Render service, production startup, reproducible builds and the verified public Supabase CA. Document how to use a restricted runtime role and apply future migrations.
- [x] Provision the restricted Supabase runtime login. Verify hostname-validated TLS, denied administrative work and DELETE, and hosted application persistence across fresh pools.
- [x] Verify the current runtime credential privately and scan release files for credential values and private paths.
- [x] Obtain authorization to publish `main` to `SarthakKGP/LeadOps` and provide Render deployment instructions.
- [x] Publish `main` to the public GitHub repository and verify the full history and repository tree without authentication.
- [x] Verify the temporary public frontend, Swagger, readiness, curl intake and persisted trace using the restricted hosted database login.
- [ ] Deploy to a lasting host and verify its restart, cold start and public outbound delivery. The Render Blueprint remains available.
- [x] Write README with local curl, actual screenshots and deployment instructions. Verify DECISIONS.md renders as one page.
- [x] Add the verified public submission links, working live curl command and temporary availability limitations to README.
- [x] Prepare the FadeHost Free Python 3.13 build and document the existing restricted Supabase role, TLS settings and application quotas.
- [ ] Keep the temporary demo available for the evaluation window. Recheck live Gemini on the public endpoint when provider responses recover.

Acceptance is the public URL and public repository working independently of local setup, authentic incremental Git history, a reproducible unauthenticated smoke check, and the complete submission checklist.
