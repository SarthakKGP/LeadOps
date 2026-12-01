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

## Implementation evidence

No application bug or test result has been observed. For each real issue, record date, observed behavior, reproduction, cause, fix and the executed verification. Use this evidence to write the final one-page DECISIONS.md, including the four PDF decisions, a genuine fixed bug or failure mode, and what two additional weeks would buy.
