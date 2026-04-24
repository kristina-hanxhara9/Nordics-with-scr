#!/usr/bin/env bash
# Scrape ONLY Denmark + rebuild the combined xlsx. Use this when NO/FI/SE
# CSVs are already in output/ (from a previous full run or a git pull).
set -u
cd "$(dirname "$0")"

PY="${PY:-.venv/bin/python}"
[ -x "$PY" ] || PY=python3

set -a
[ -f .env ] && . ./.env
set +a

echo "=== Denmark (Datafordeler) ==="
$PY -m src.main --country DK --log-level INFO

echo
echo "=== Rebuilding output/nordics_combined.xlsx ==="
$PY src/combine_to_xlsx.py

echo
echo "✅ Done. Open output/nordics_combined.xlsx"
