# LeadOps development tracker

Updated 1 December 2026 (Asia/Kolkata). Deadline is December 3 EOD at roughly two hands-on hours per day. Only Phase 0 has been authorized. Acceptance checks for the application remain planned.

| Phase | Status | Dependencies |
| --- | --- | --- |
| 0. Engineering specification | Complete | Local PS.pdf and published provider documentation |
| 1. Core backend pipeline | Ready for user authorization | Phase 0 and a Gemini project for the live smoke check |
| 2. Persistence, deduplication and batch | Pending | Phase 1 and a test PostgreSQL connection |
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

- [ ] Initialize Git and commit the actual Phase 0 baseline before implementation. Add the FastAPI skeleton and validate the public intake request/response contract.
- [ ] Implement Gemini structured extraction, grounding, bounded failure handling and trace events.
- [ ] Implement shared safe HTTP, DNS/MX, website enrichment and deterministic routing.
- [ ] Run relevant Pytest cases and, with an available key, a synthetic live Gemini/enrichment smoke check.

Acceptance is an intake contract matching the PDF, clear 400s, no fabricated evidence, real provider results with safe failure, and routing tests including the 0.75 edge. Any temporary test storage wiring must be clearly identified, and durable behavior is accepted in Phase 2.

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
