# Deploy LeadOps on FadeHost Free

Create a **Web app or API** on the **Free** plan. Connect `SarthakKGP/LeadOps`, choose `main`, and set the language to **Python 3.13**. Use the repository root. The Free plan provides 256 MB of RAM and 0.25 vCPU. Its public address can sleep when idle. [FadeHost app hosting](https://www.fadehost.com/docs/app-hosting/) · [Free plan limits](https://www.fadehost.com/docs/app-free-plan/)

| Setting | Value |
| --- | --- |
| Build command | `bash deploy/build-fadehost.sh` |
| Start command | `bash deploy/start.sh` |
| Health check path, if offered | `/api/health` |

The build installs the locked Python dependencies and compiles Vite with `npm ci`. If Node 26.13.0 and npm are absent from the Python build environment, it downloads the pinned official Linux Node distribution, verifies SHA-256, and uses it for the build. Keep FadeHost's injected `PORT`. One Uvicorn worker serves the compiled React assets, the API and Swagger on the same address.

## Environment variables

| Name | Value |
| --- | --- |
| `DATABASE_URL` | Secret. Use the `leadops_app.PROJECT_REF` Supabase Session pooler URL on port `5432` with the rotated password URI-encoded. |
| `GEMINI_API_KEY` | Secret. Use the active Free Tier Gemini key. |
| `DATABASE_SSL_ROOT_CERT` | `deploy/supabase-prod-ca-2021.crt` |
| `DATABASE_TIMEOUT_SECONDS` | `10` |
| `DATABASE_POOL_MAX` | `3` |
| `PUBLIC_APP_ORIGIN` | `https://leadops.fadehost.app` or the actual assigned HTTPS origin if it differs |
| `GEMINI_MODEL` | `gemini-3.1-flash-lite` |
| `GEMINI_REQUESTS_PER_MINUTE` | `12` |
| `GEMINI_INPUT_TOKENS_PER_MINUTE` | `200000` |
| `GEMINI_REQUESTS_PER_DAY` | `400` |
| `PIPELINE_CONCURRENCY` | `2` |
| `PUBLIC_REQUESTS_PER_MINUTE_PER_IP` | `120` |
| `PUBLIC_REQUESTS_PER_MINUTE_GLOBAL` | `300` |
| `PUBLIC_MUTATIONS_PER_MINUTE_PER_IP` | `15` |
| `PUBLIC_MUTATIONS_PER_MINUTE_GLOBAL` | `60` |

Paste secrets only into FadeHost's environment fields. LeadOps enforces hostname and CA validation with `sslmode=verify-full`. The existing Supabase migrations are already applied. Keep the owner connection on the operator machine for future migrations. FadeHost Free permits outbound TCP 5432 and DNS and HTTPS for enrichment and Gemini. [Restricted database role](database.md) · [FadeHost firewall](https://www.fadehost.com/docs/app-firewall/)

After startup, open `/`, `/docs`, and `/api/health` on the assigned URL. The health endpoint must return `200` and `{"status":"ok"}` to confirm that the running app can reach the migrated database. Check FadeHost's build and memory metrics after the first deploy. Only publish the new demo address after those checks pass.
