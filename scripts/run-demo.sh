#!/usr/bin/env bash
set -euo pipefail

uv run uvicorn app:app --host 127.0.0.1 --port 8321 &
prediction_pid=$!

cleanup() {
  kill "$prediction_pid" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

for _ in {1..160}; do
  if curl -fsS http://127.0.0.1:8321/api/zones >/dev/null 2>&1; then
    break
  fi
  sleep 0.25
done

PREDICTION_URL=http://127.0.0.1:8321 npm start
