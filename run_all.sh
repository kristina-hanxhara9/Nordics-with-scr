#!/usr/bin/env bash
# End-to-end: scrape DK + SE + NO + FI, then combine into one .xlsx.
#
# Prereqs (one-time):
#   1. python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
#   2. cp .env.example .env   → fill in DK_DATAFORDELER_USER + DK_DATAFORDELER_API_KEY
#   3. Download Swedish bulk files into data/:
#        scb_bulkfil*.txt       (from https://bolagsverket.se/apierochoppnadata/)
#        bolagsverket_bulkfil.txt
#   4. Whitelist this machine's public IP on your Datafordeler IT-system.
#
# Then just run:  ./run_all.sh
#
set -u  # undefined-var guard; we deliberately DON'T use -e so a single
        # country's failure doesn't kill the whole run.

cd "$(dirname "$0")"

if [ -f .venv/bin/python ]; then
  PY=.venv/bin/python
elif command -v python3 >/dev/null; then
  PY=python3
else
  echo "❌ No python3 found. Install Python 3.11+ and re-run." >&2
  exit 1
fi

if [ ! -f .env ]; then
  echo "⚠️  .env not found — copying .env.example → .env. Edit it with your Datafordeler creds." >&2
  cp .env.example .env
fi

# --- sanity checks --------------------------------------------------------
SE_FILES_FOUND=$(ls data/scb_bulkfil*.txt data/bolagsverket_bulkfil*.txt 2>/dev/null | wc -l | tr -d ' ')
if [ "$SE_FILES_FOUND" = "0" ]; then
  echo "⚠️  No Swedish bulk files in data/. SE scrape will be skipped." >&2
  echo "    Download from https://bolagsverket.se/apierochoppnadata/ and unzip into data/." >&2
fi

source .env 2>/dev/null || true
if [ -z "${DK_DATAFORDELER_API_KEY:-}" ]; then
  echo "ℹ️  DK_DATAFORDELER_API_KEY not set — DK will use cvrapi.dk fallback (limited, daily quota)." >&2
fi

# --- scrape ---------------------------------------------------------------
LOG_LEVEL="${LOG_LEVEL:-INFO}"

echo ""
echo "=== Norway (brreg) ==="
$PY -m src.main --country NO --log-level "$LOG_LEVEL"

echo ""
echo "=== Finland (PRH) ==="
$PY -m src.main --country FI --log-level "$LOG_LEVEL"

echo ""
echo "=== Denmark (Datafordeler or cvrapi.dk fallback) ==="
$PY -m src.main --country DK --log-level "$LOG_LEVEL"

if [ "$SE_FILES_FOUND" != "0" ]; then
  echo ""
  echo "=== Sweden (SCB + Bolagsverket bulk) ==="
  $PY -m src.main --country SE --log-level "$LOG_LEVEL"
fi

# --- combine --------------------------------------------------------------
echo ""
echo "=== Combining into output/nordics_combined.xlsx ==="
$PY src/combine_to_xlsx.py

echo ""
echo "✅ Done. Open output/nordics_combined.xlsx"
