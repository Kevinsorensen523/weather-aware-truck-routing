#!/usr/bin/env bash
# Builds and (re)starts the app from the current checkout. Run from the repo root.
set -euo pipefail

STATIC_DIR="${STATIC_DIR:-/srv/weather-routing/dist}"
SERVICE="${SERVICE:-weather-routing}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8000/api/health/}"

echo "== Backend dependencies"
test -d backend/.venv || python3 -m venv backend/.venv
backend/.venv/bin/pip install --quiet --upgrade pip
backend/.venv/bin/pip install --quiet -r backend/requirements.txt

echo "== Frontend build"
(cd frontend && npm ci --no-audit --no-fund --silent && npm run build --silent)

echo "== Publish static files (atomic swap, previous build kept as .old)"
STAGING="$STATIC_DIR.new"
PREVIOUS_BUILD="$STATIC_DIR.old"
mkdir -p "$STAGING"
rsync -a --delete frontend/dist/ "$STAGING/"
if [ -d "$PREVIOUS_BUILD" ]; then rm -r "$PREVIOUS_BUILD"; fi
if [ -d "$STATIC_DIR" ]; then mv "$STATIC_DIR" "$PREVIOUS_BUILD"; fi
mv "$STAGING" "$STATIC_DIR"

echo "== Restart backend"
sudo systemctl restart "$SERVICE"

echo "== Health check"
for _ in $(seq 1 20); do
  if curl -fsS "$HEALTH_URL" >/dev/null 2>&1; then
    echo "Healthy"
    exit 0
  fi
  sleep 1
done
echo "Health check failed: $HEALTH_URL" >&2
sudo journalctl -u "$SERVICE" -n 30 --no-pager >&2 || true
exit 1
