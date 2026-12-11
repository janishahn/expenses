#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

export PATH="$HOME/.local/bin:$PATH"
export EXPENSES_ENV="${EXPENSES_ENV:-Production}"

exec uv run --no-dev uvicorn expenses.app:app \
  --workers 1 \
  --host 0.0.0.0 \
  --port "${EXPENSES_HTTP_PORT:-8000}" \
  --proxy-headers \
  --forwarded-allow-ips "${EXPENSES_FORWARDED_ALLOW_IPS:-127.0.0.1}"
