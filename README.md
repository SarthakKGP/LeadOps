# LeadOps

**Lead intake, qualification, and review with an auditable execution trace.** Sales inquiries arrive as messages, forms, transcripts, and inconsistent spreadsheets. LeadOps turns those inputs into a reviewable queue and shows the evidence behind each routing and delivery decision.

## Product

- Paste an inquiry, try a synthetic preset, upload a CSV of up to 50 rows, or submit directly to the public inbound API.
- Inspect extracted fields, live DNS/MX and website checks, routing rules, model retries, and webhook attempts in the lead detail.
- Correct, approve, or reject leads that need review. Export the entire active filter as CSV.
- Configure a public HTTP(S) destination and deliver qualified or approved leads through a durable outbox. Delivery has its own status and manual retry.

| Lead dashboard | Execution trace |
| --- | --- |
| [![LeadOps dashboard](docs/screenshots/dashboard.png)](docs/screenshots/dashboard.png) | [![LeadOps execution trace](docs/screenshots/trace.png)](docs/screenshots/trace.png) |

Screenshots show the compiled app with synthetic records and test-provider fixtures.

## Architecture

```mermaid
flowchart LR
  UI[React dashboard] --> API[FastAPI]
  Direct[CSV or direct JSON] --> API
  API --> DB[(Supabase PostgreSQL)]
  DB --> Worker[Bounded lead worker]
  Worker --> Gemini[Gemini structured extraction]
  Worker --> Verify[DNS MX and website checks]
  Worker --> Rules[Deterministic routing]
  Rules --> DB
  API --> Review[Versioned human review]
  Review --> DB
  DB --> Outbox[Webhook outbox worker]
  Outbox --> Receiver[Public HTTP/S receiver]
```

**Stack:** React, Vite, Tailwind, FastAPI, Pydantic, Psycopg, Supabase PostgreSQL, Gemini, dnspython, HTTPX/HTTPCore, Pytest, and Render.

The queue claims work using PostgreSQL row locks and leases. Two lead slots and separately bounded DNS/HTTP operations keep work predictable. Every Gemini request and retry reserves capacity against rolling RPM and estimated input TPM and a Pacific-day request cap. A provider 429 records a shared cooldown. Jobs retain their progress, and malformed rows record their own outcomes.

Normalization collapses whitespace and applies Unicode NFC before hashing the inquiry with SHA-256. PostgreSQL enforces uniqueness across sources. Every submission keeps its source and points to the same canonical lead on replay. Gemini responses are schema-checked and grounded in the original text. An exhausted retry preserves the input with a review fallback.

### Gemini quota

The LeadOps AI Studio project uses `gemini-3.1-flash-lite` on the Free Tier.

| Budget | Confirmed project quota | LeadOps ceiling |
| --- | ---: | ---: |
| Requests per minute | 15 | 12 |
| Input tokens per minute | 250,000 | 200,000 |
| Requests per day | 500 | 400 |

LeadOps runs two lead-processing slots. The local template and Render Blueprint use the same ceilings. Confirm the quota again if the Gemini project or model changes.

**Routing:** Qualified sales or partnership inquiries need a grounded contact, confidence of at least 0.75, and qualifying business MX or aligned website evidence. Free email, support, uncertainty, and verification conflicts go to review. Spam and clear gibberish are rejected. Review edits preserve the initial response. Approval and its outbox entry are committed together, and delivery retries reuse one event ID.

PostgreSQL stores leads, submissions, batches, trace events, quota reservations, webhook destinations, and delivery attempts in a private schema. Migrations are versioned. The worker saves extraction before enrichment so a restarted app can resume from a checkpoint.

## Local setup

Run from the repository root with Python 3.15.2 and Node 26.13.0. Put the backend settings in the ignored root `.env`, using [the template](.env.example) as a reference. Keep credentials out of shell history and frontend variables.

| Setting | Purpose |
| --- | --- |
| `DATABASE_URL` | Supabase PostgreSQL Session pooler on port 5432. Use a migration-capable role for migrations, then a restricted runtime role. |
| `DATABASE_SSL_ROOT_CERT` | For the Supabase pooler, use `deploy/supabase-prod-ca-2021.crt` or the verified local equivalent. This is a path to a public CA file. The driver always uses `verify-full`. |
| `DATABASE_TIMEOUT_SECONDS` | The hosted connection was verified with 10 seconds. |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Server-side API key and model; the default model is `gemini-3.1-flash-lite`. |
| `GEMINI_REQUESTS_PER_MINUTE`, `GEMINI_INPUT_TOKENS_PER_MINUTE`, `GEMINI_REQUESTS_PER_DAY` | Set ceilings at or below this project's actual limits in Google AI Studio. |
| `PUBLIC_APP_ORIGIN` | Actual origin for the webhook self-destination guard. The Render start script uses `RENDER_EXTERNAL_URL` by default. |
| `PUBLIC_REQUESTS_PER_MINUTE_*`, `PUBLIC_MUTATIONS_PER_MINUTE_*` | Per-peer and global limits for the open API. |

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
.\.venv\Scripts\python.exe -m backend.app.migrate
npm ci --prefix frontend
npm run --prefix frontend build
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --loop backend.app.runtime:uvicorn_loop --host 127.0.0.1 --port 8000
```

Open [the dashboard](http://127.0.0.1:8000/) or [Swagger](http://127.0.0.1:8000/docs). For Vite development, keep FastAPI running and run `npm run --prefix frontend dev` in a second terminal. The development proxy sends relative API calls from port 5173 to FastAPI.

### Test

```powershell
.\.venv\Scripts\python.exe -m pytest -q backend\tests
npm run --prefix frontend lint
npm run --prefix frontend build
```

Set `LEADOPS_TEST_DATABASE_URL` and, if needed, `LEADOPS_TEST_DATABASE_SSL_ROOT_CERT` to enable PostgreSQL integration tests. Use an isolated test database with schema-creation permission. Tests create and remove their own randomly named schemas. See the [engineering log](ENGINEERING_LOG.md) for fixture, browser, and live integration evidence.

## API and review

### Local request

```bash
curl --fail-with-body http://127.0.0.1:8000/api/ingest \
  -H 'Content-Type: application/json' \
  --data '{"source":"form","raw_text":"Can you quote a workflow integration? Please reply to leadops.synthetic.demo@gmail.com."}'
```

The API returns 201 for a new lead, 200 on a completed replay, and 400 for missing, blank, or non-string `raw_text`. A response has this structure. Values depend on extraction and live enrichment.

```json
{
  "lead_id": "00000000-0000-4000-8000-000000000001",
  "status": "NEEDS_REVIEW",
  "extracted": {
    "contact_name": null, "email": "leadops.synthetic.demo@gmail.com",
    "company_name": null, "company_domain": null, "intent": "SALES", "urgency": "LOW",
    "budget": null, "summary": "Requests a workflow integration quote.",
    "confidence_score": 0.9, "missing_fields": ["contact_name", "company_name", "company_domain", "budget"]
  },
  "enrichment": {
    "domain_valid": true, "is_free_email": true, "website_live": false,
    "website_status_code": null, "website_title": null, "enrichment_errors": []
  },
  "routing_reason": "The contact uses a free email provider."
}
```

CSV expects `source,raw_text` and optional `external_id`. Sources are `email`, `form`, `dm`, and `transcript`. UTF-8 BOM, quoted commas and multiline cells are accepted.

```csv
source,raw_text,external_id
form,"Could you share your workflow integration pricing?",demo-1
```

Set a public receiver in **Webhook settings**. Open a lead in **Needs review**, correct its fields, and supply a reason when approving or rejecting it. Inspect the delivery status and attempts separately from lead qualification. Use **Retry delivery** for an eligible failure. A receiver can accept a request before LeadOps records its response, so idempotency depends on receiver cooperation.

## Security and limitations

Keys stay server-side. SQL is parameterized and the database connection verifies the pooler hostname. The egress client rejects private and reserved addresses, pins validated IPs, and blocks webhook redirects. Input bytes, batch size, workers and provider use are bounded. CSV export escapes spreadsheet formulas. Browser rendering treats user text as text.

The assignment requires an unauthenticated shared workspace. Anyone with the URL can read or change demo data and settings, and distributed traffic can consume available capacity. Use synthetic data. Request counters reset on restart. The Render launch settings use transport peers for throttling, so visitors behind a shared proxy may share a budget. Identical independent messages can merge. DNS and website reachability are signals for routing. Render Free can sleep after inactivity, which pauses work until the app wakes. PostgreSQL retains the queue during that pause.

## Publication and Render

For the card-free FadeHost setup, see the [FadeHost Free deployment guide](deploy/fadehost.md).

The [Blueprint](render.yaml) defines one free native Python service. It builds the locked frontend, binds one Uvicorn worker to Render's `PORT`, and checks `/api/health`. Render reads the tracked **public Supabase CA** at `deploy/supabase-prod-ca-2021.crt`. The ignored local certificate and credentials remain in the workspace. [Render Free](https://render.com/docs/free) · [Supabase TLS](https://supabase.com/docs/guides/platform/ssl-enforcement)

1. In the Render Dashboard, select **New → Blueprint**, connect `SarthakKGP/LeadOps`, and select `main` with the root `render.yaml`. [Render Blueprint setup](https://render.com/docs/infrastructure-as-code)
2. Confirm the preview shows one **Free** web service and no Render database. LeadOps uses the existing Supabase project where both migrations have already been applied. Apply any future migrations locally with the owner connection. [Runtime role setup](deploy/database.md)
3. Enter the restricted `DATABASE_URL` and `GEMINI_API_KEY` directly in Render's secret fields. The restricted Session pooler login passed hosted readiness, intake and restart persistence checks with `verify-full`. The Blueprint supplies the tracked public CA and the application's Gemini ceilings.
4. Once the service is live, open the dashboard, `/api/health` and `/docs`. Verify the inbound API and its 400 contract, batch and review flows, delivery, and export from a clean session. Then record the public URLs and the verified live curl command below.

### Final submission links

- Public frontend · [LeadOps demo](https://endless-forbes-vacuum-cooked.trycloudflare.com/)
- Public API · [Swagger](https://endless-forbes-vacuum-cooked.trycloudflare.com/docs) · [Readiness](https://endless-forbes-vacuum-cooked.trycloudflare.com/api/health)
- Public GitHub URL · [SarthakKGP/LeadOps](https://github.com/SarthakKGP/LeadOps)

The submission demo runs on the developer's Windows machine through a temporary Cloudflare Quick Tunnel. The link needs the machine awake and both the app and tunnel processes running. Restarting the tunnel assigns a new URL. The shared public workspace is for synthetic inputs only. [Cloudflare Quick Tunnel availability](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)

### Tested live intake

Run this from Bash or Git Bash. The first submission returned HTTP 201. The exact command was replayed and returned HTTP 200 with the original decision. Both fresh business inquiries in the public smoke went to `NEEDS_REVIEW` after transient Gemini failures. Their inputs, decisions and traces persisted. The application skipped enrichment on those records because extraction was unavailable. Independent live MX and website checks for `python.org` passed.

```bash
curl --fail-with-body --silent --show-error \
  'https://endless-forbes-vacuum-cooked.trycloudflare.com/api/ingest' \
  -H 'Content-Type: application/json' --data-binary @- <<'JSON'
{"source":"form","external_id":"submission-sales-demo","raw_text":"Hello, I'm Jordan Demo at Python Software Foundation. Could you send a sales quote for a 12-seat workflow integration? Our budget is USD 7,500 and we want to start this month. Please reply to leadops-tunnel-demo@python.org. Our website is https://www.python.org/."}
JSON
```

Engineering trade-offs are in [DECISIONS.md](DECISIONS.md). Requirement coverage is in [TRACEABILITY.md](TRACEABILITY.md).
