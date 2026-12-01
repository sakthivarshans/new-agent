#!/usr/bin/env bash
# Starts OCR service, backend and frontend for local development (3 processes).
# Requires: .env at the project root, and the three environments from the README installed.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
trap 'kill 0' EXIT
( cd "$ROOT/paddleocr-service" && ${OCR_PY:-python} -m uvicorn ocr_service.main:app --host 0.0.0.0 --port "${OCR_PORT:-8001}" ) &
( cd "$ROOT/backend" && ${BACKEND_PY:-python} -m uvicorn app.main:app --host 0.0.0.0 --port "${BACKEND_PORT:-8000}" --reload ) &
( cd "$ROOT/frontend" && npm run dev ) &
wait
