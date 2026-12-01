# LeadOps agent instructions

These instructions apply throughout the repository.

- Before implementing anything, read SPEC.md and PROGRESS.md. Follow the original assignment in local PS.pdf as the primary source of truth. Use TRACEABILITY.md to check coverage. If the PDF is unavailable, report that and surface any source-dependent uncertainty.
- Implement only the phase the user has authorized. Wait for their instruction before starting a future phase. Surface proposed changes to architecture or API contracts and resolve them with the user before implementing them.
- Prefer simple, modular, maintainable code that fits the assignment, the deadline and the free tiers. Preserve working functionality and existing callers when adding features.
- Keep secrets server-side and out of Git, logs, browser bundles, payloads and examples. Keep the assignment PDF private unless publication is explicitly permitted.
- Use real external integrations in the application. Never fabricate API responses, enrichment results, measured latency, bugs, test results or implementation status. Mock external services only in clearly identified automated tests.
- Execute relevant tests after every implementation milestone and report what ran and what happened. Claim a pass only after execution. Report actual bugs, failures, unverified behavior and unresolved limitations.
- Update PROGRESS.md after each implementation phase. Keep ENGINEERING_LOG.md current with decisions and observed failure/fix evidence. Explain important decisions in beginner-friendly terms the user can defend.
- Maintain an authentic incremental Git history. Never invent commits, backdate progress or claim work was committed when it was not.
- Obtain the user's approval before destructive operations or external deployment.
