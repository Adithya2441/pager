#!/usr/bin/env bash
# Renders the write-up to PDF: docs/EVAL_REPORT.md and docs/ATTACK_TRACES.md through pandoc and
# docs/slides/slides.html, each printed by headless Chrome. Set CHROME if it is not in the default place.
#
#   scripts/build-docs.sh      # make docs
set -euo pipefail

REPO=$(cd "$(dirname "$0")/.." && pwd)
CHROME=${CHROME:-"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"}
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

pdf() {  # pdf <html file> <output pdf>
  "$CHROME" --headless=new --disable-gpu --no-pdf-header-footer --run-all-compositor-stages-before-draw \
    --virtual-time-budget=5000 --print-to-pdf="$2" "file://$1" 2>/dev/null
  echo "$2"
}

for doc in EVAL_REPORT ATTACK_TRACES; do
  pandoc "$REPO/docs/$doc.md" --from gfm+yaml_metadata_block --to html5 --standalone --embed-resources \
    --css "$REPO/docs/report.css" --metadata pagetitle="$doc" -o "$WORK/$doc.html"
  pdf "$WORK/$doc.html" "$REPO/docs/$doc.pdf"
done
pdf "$REPO/docs/slides/slides.html" "$REPO/docs/slides/slides.pdf"
