# LeadOps development tracker

Updated 2 December 2026 (Asia/Kolkata). Deadline is December 3 EOD at roughly two hands-on hours per day. Phases 0 and 1 were authorized. Phase 2 awaits authorization.

| Phase | Status | Dependencies |
| --- | --- | --- |
| 0. Engineering specification | Complete | Local PS.pdf and published provider documentation |
| 1. Core backend pipeline | Implemented and verified locally with live Gemini | Project billing tier and exact quotas still need AI Studio confirmation before deployment |
| 2. Persistence, deduplication and batch | Awaiting authorization | Phase 1 and a test PostgreSQL connection |
| 3. Human review, outbound webhook and frontend | Pending | Phase 2 and a controllable public receiver for a smoke check |
| 4. Security audit, testing and bug fixes | Pending | Phase 3 and repeatable fixtures |
| 5. Deployment, documentation and submission | Pending | Phase 4, user deployment approval, and verified free-tier accounts |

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
- [ ] Confirm the project's billing tier and exact quotas in Google AI Studio before deployment. Live calls succeeded with no observed 429, establishing access for the tested requests.

Local acceptance includes the PDF intake envelope and validation errors, honest fallback and measured trace, 0.75 threshold and routing precedence, plus connection-safety regression checks. The local process retains only the 100 most recent intake results and clears them on restart. Durable storage, quota accounting, deduplication and batch ingestion belong to Phase 2.

## Phase 2 · Persistence, deduplication and batch

- [ ] Add Postgres migrations, stage checkpoints, submission audit and restart recovery.
- [ ] Add normalized SHA-256 uniqueness and concurrent duplicate handling.
- [ ] Add CSV parsing, persistent row progress, bounded claims and provider quota reservations.
- [ ] Run real-Postgres concurrency and restart checks plus a 25–50 row batch fixture.

Acceptance is data surviving a restart, one canonical lead for a concurrent replay, isolated row failures, visible progress and measured provider pacing.

## Phase 3 · Human review, webhook and frontend

- [ ] Implement review versions, history and validated edits, including rechecked contact domains.
- [ ] Implement persisted URL settings, outbox, attempts and manual retry.
- [ ] Build intake and three presets, batch progress, filters, export and expandable execution trace.
- [ ] Test the complete workflow, including a real receiver if available.

Acceptance is clean-session access, persisted filtered/exported results, review with original evidence intact, and one logical delivery with recorded attempts and clear retry status.

## Phase 4 · Security audit, testing and bug fixes

- [ ] Verify request/rate limits, SQL parameterization, CORS and secret handling.
- [ ] Test private-address and rebinding protection, redirect rules, CSV formulas, unsafe inputs, and quota exhaustion.
- [ ] Run regression and end-to-end tests. Record real bugs, fixes and remaining risks.

Acceptance is evidence from executed checks covering the security controls and the PDF's edge cases. Record any unresolved gap before deployment.

## Phase 5 · Deployment, documentation and submission

- [ ] Verify each account and its free allocations, DB pooler/TLS and hosted egress. Obtain authorization for external deployment.
- [ ] Publish the public GitHub repository and deploy the frontend and API. Confirm persistence, cold/warm access and live outbound retry.
- [ ] Write README with the working deployed curl example and the one-page DECISIONS.md from actual evidence.
- [ ] Verify the submission URLs and evaluation-window availability, then prepare the submission materials for the user.

Acceptance is the public URL and public repository working independently of local setup, authentic incremental Git history, a reproducible unauthenticated smoke check, and the complete submission checklist.
