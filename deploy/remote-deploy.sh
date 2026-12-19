#!/usr/bin/env bash
# Installed on the server as /usr/local/bin/weather-routing-deploy and used as the
# forced command of the CI deploy key. Accepts exactly: "deploy <40-char sha>".
set -euo pipefail

REPO_DIR="${REPO_DIR:-/home/ubuntu/weather-aware-truck-routing}"
DEPLOY_BRANCH="${DEPLOY_BRANCH:-production}"
REQUEST="${SSH_ORIGINAL_COMMAND:-${1:-}}"

if [[ ! "$REQUEST" =~ ^deploy\ ([0-9a-f]{40})$ ]]; then
  echo "Rejected command. Expected: deploy <commit sha>" >&2
  exit 2
fi
SHA="${BASH_REMATCH[1]}"

exec 9>/tmp/weather-routing-deploy.lock
flock -n 9 || { echo "Another deploy is running." >&2; exit 3; }

cd "$REPO_DIR"
git fetch --quiet origin "$DEPLOY_BRANCH"
if ! git merge-base --is-ancestor "$SHA" "origin/$DEPLOY_BRANCH"; then
  echo "Commit $SHA is not on origin/$DEPLOY_BRANCH." >&2
  exit 4
fi

PREVIOUS="$(git rev-parse HEAD)"
git checkout --quiet --force --detach "$SHA"
echo "Deploying $SHA (previous $PREVIOUS)"

if ! bash deploy/build.sh; then
  echo "Deploy failed, rolling back to $PREVIOUS" >&2
  git checkout --quiet --force --detach "$PREVIOUS"
  bash deploy/build.sh || true
  exit 1
fi
echo "Deployed $SHA"
