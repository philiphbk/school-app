#!/usr/bin/env bash
# HTTP smoke test for the web → API → PostgreSQL path.
#
#   scripts/smoke.sh                 check that everything reports ready
#   scripts/smoke.sh --expect-down   check that web and API report 503
#
# WEB_URL and API_URL default to the local development servers.
set -euo pipefail

WEB_URL="${WEB_URL:-http://localhost:3000}"
API_URL="${API_URL:-http://127.0.0.1:8000}"
expect="up"
[[ "${1:-}" == "--expect-down" ]] && expect="down"

failures=0

check() {
  local name="$1" url="$2" want_code="$3" want_body="$4"
  local body code
  body="$(curl -sS --max-time 10 -w $'\n%{http_code}' "$url" || printf '\n000')"
  code="${body##*$'\n'}"
  body="${body%$'\n'*}"
  if [[ "$code" == "$want_code" && "$body" == "$want_body" ]]; then
    echo "ok    $name → $code $body"
  else
    echo "FAIL  $name → $code $body (expected $want_code $want_body)"
    failures=$((failures + 1))
  fi
}

check "api liveness" "$API_URL/health/live" 200 '{"status":"ok"}'
if [[ "$expect" == "up" ]]; then
  check "api readiness" "$API_URL/health/ready" 200 '{"status":"ok"}'
  check "web readiness" "$WEB_URL/api/readiness" 200 '{"status":"ok"}'
else
  check "api readiness" "$API_URL/health/ready" 503 '{"status":"unavailable"}'
  check "web readiness" "$WEB_URL/api/readiness" 503 '{"status":"unavailable"}'
fi

exit "$failures"
