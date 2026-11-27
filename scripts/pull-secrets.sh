#!/usr/bin/env bash
# Fill .env from Google Secret Manager without echoing any value.
# Usage: scripts/pull-secrets.sh [SECRET_NAME ...]   (default: OPENAI_API_KEY)
set -euo pipefail
PROJECT="${GCP_PROJECT:-agentic-ai-adi-01}"
cd "$(dirname "$0")/.."
[ -f .env ] || cp .env.example .env
chmod 600 .env
for name in "${@:-OPENAI_API_KEY}"; do
  value="$(gcloud secrets versions access latest --secret="$name" --project="$PROJECT")"
  tmp="$(mktemp)"
  grep -v "^${name}=" .env > "$tmp" || true
  printf '%s=%s\n' "$name" "$value" >> "$tmp"
  mv "$tmp" .env && chmod 600 .env
  echo "set $name (${#value} chars)"
done
