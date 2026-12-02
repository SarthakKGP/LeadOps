#!/usr/bin/env bash
set -eu
export PUBLIC_APP_ORIGIN="${PUBLIC_APP_ORIGIN:-${RENDER_EXTERNAL_URL:-}}"
exec python -m uvicorn backend.app.main:app --host 0.0.0.0 --port "${PORT:-8000}" \
  --workers 1 --limit-concurrency 64 --no-proxy-headers
