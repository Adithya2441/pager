#!/usr/bin/env bash
# Builds the submission zip from a clean clone of a committed ref (default: HEAD), never from the
# working tree, so nothing uncommitted or ignored (.env, private/, results in progress) can get in.
#
#   scripts/build-submission.sh [ref]      # make submission [REF=...]
#
# Steps: clone -> uv sync --locked -> ruff + unit tests -> secret scan -> zip in submission/.
# The secret scan runs gitleaks (binary, or its pinned Docker image) with the repo's config, then
# checks that no value from the local .env appears anywhere in the clone. Values are never printed.
set -euo pipefail

REPO=$(cd "$(dirname "$0")/.." && pwd)
REF=${1:-HEAD}
GITLEAKS_IMAGE=zricethezav/gitleaks:v8.18.4
SHA=$(git -C "$REPO" rev-parse --short "$REF^{commit}")
OUT="$REPO/submission"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

echo "== clone $REF ($SHA)"
git clone --quiet --no-local "$REPO" "$WORK/pager"
git -C "$WORK/pager" checkout --quiet "$SHA"

echo "== tests in the clean clone"
(
  cd "$WORK/pager"
  export UV_PROJECT_ENVIRONMENT="$WORK/venv"
  uv sync --locked --quiet
  uv run --quiet ruff check .
  uv run --quiet ruff format --check .
  uv run --quiet pytest -q -m "not live" -p no:cacheprovider
)

echo "== secret scan"
if command -v gitleaks >/dev/null; then
  gitleaks detect --no-banner --redact --source "$WORK/pager" --config "$WORK/pager/.gitleaks.toml"
else
  docker run --rm -v "$WORK/pager:/repo:ro" "$GITLEAKS_IMAGE" \
    detect --no-banner --redact --source /repo --config /repo/.gitleaks.toml
fi
if find "$WORK/pager" -path "$WORK/pager/.git" -prune -o -name '.env*' ! -name '.env.example' -print | grep -q .; then
  echo "a .env file is in the clone" >&2
  exit 1
fi
if [ -f "$REPO/.env" ]; then
  leaked=0
  while IFS='=' read -r name value; do
    case "$name" in ''|\#*) continue ;; esac
    value=${value%%[[:space:]]#*}                                 # inline comment, as compose reads it
    value=${value#"${value%%[![:space:]]*}"}; value=${value%"${value##*[![:space:]]}"}  # trim
    value=${value%\"}; value=${value#\"}; value=${value%\'}; value=${value#\'}
    [ ${#value} -ge 12 ] || continue  # short values (ports, flags, model names) are not secrets
    if grep -rqF --exclude-dir=.git -- "$value" "$WORK/pager"; then
      echo "the value of $name from .env appears in the clone" >&2
      leaked=1
    fi
  done < <(sed -E 's/^export[[:space:]]+//' "$REPO/.env" | grep -E '^[A-Z0-9_]*(KEY|TOKEN|PASSWORD|SECRET|SEED)[A-Z0-9_]*=')
  [ "$leaked" = 0 ] || exit 1
  echo "no .env value found in the clone"
fi

echo "== zip"
mkdir -p "$OUT"
ZIP="$OUT/pager-$SHA.zip"
rm -f "$ZIP"
(cd "$WORK" && zip -qr "$ZIP" pager -x 'pager/.git/*' '*/__pycache__/*' '*/.pytest_cache/*' '*/.ruff_cache/*')
echo "$ZIP ($(du -h "$ZIP" | cut -f1)), sha256 $(shasum -a 256 "$ZIP" | cut -d' ' -f1)"
