#!/usr/bin/env bash
# Smoke check: launch the Coverage app on an ephemeral localhost port,
# verify it serves HTTP 200, then stop it. Exit 0 on success, 1 on failure.
# No processes are left running. Usage: bash scripts/smoke-check.sh
set -u

cd "$(dirname "$0")/.." || exit 1   # repo root

LOG=$(mktemp /tmp/coverage-smoke.XXXXXX.log)

# Pick an ephemeral free port.
PORT=$(.venv/bin/python -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')

COVERAGE_PORT="$PORT" .venv/bin/python app.py >"$LOG" 2>&1 &
APP_PID=$!

cleanup() {
  kill "$APP_PID" 2>/dev/null
  wait "$APP_PID" 2>/dev/null
  rm -f "$LOG"
}
trap cleanup EXIT

for i in $(seq 1 30); do
  sleep 1
  code=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:$PORT/" || true)
  if [ "$code" = "200" ]; then
    echo "SMOKE OK: app served HTTP 200 on 127.0.0.1:$PORT after ${i}s"
    exit 0
  fi
  if ! kill -0 "$APP_PID" 2>/dev/null; then
    echo "SMOKE FAIL: app process died; log tail:"
    tail -5 "$LOG"
    exit 1
  fi
done

echo "SMOKE FAIL: no HTTP 200 within 30s; log tail:"
tail -5 "$LOG"
exit 1
