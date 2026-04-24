#!/usr/bin/env bash
# One-command run. Usage: bash run.sh [segment]
# If no segment given, runs all four. Assumes Swedish bulk files are in ./data/
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -d .venv ]; then
    python3 -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
pip install -q -r requirements.txt

SEG_ARGS=()
if [ $# -gt 0 ]; then
    SEG_ARGS=(--segment "$1")
fi
mkdir -p output data

# Find Sweden bulk files. SCB's portal names them with a timestamp suffix
# (scb_bulkfil_JE_<date>_<id>.txt); Bolagsverket's file is just bolagsverket_bulkfil.txt.
SE_FILES=()
shopt -s nullglob
for f in data/bolagsverket_bulkfil*.txt data/scb_bulkfil*.txt; do
    SE_FILES+=("$f")
done
shopt -u nullglob

se_ok=true
if [ ${#SE_FILES[@]} -eq 0 ]; then
    echo "WARNING: no data/{bolagsverket,scb}_bulkfil*.txt found — Sweden will be skipped."
    echo "         Download from: https://bolagsverket.se/apierochoppnadata/nedladdningsbarafiler.2517.html"
    se_ok=false
else
    echo "Sweden bulk files detected:"
    printf '         %s\n' "${SE_FILES[@]}"
fi

run_country() {
    local country="$1"
    local -a extra=()
    if [ "$country" = "SE" ] && [ ${#SE_FILES[@]} -gt 0 ]; then
        extra=(--sweden-files "${SE_FILES[@]}")
    fi
    if [ ${#SEG_ARGS[@]} -eq 0 ] && [ ${#extra[@]} -eq 0 ]; then
        python -m src.main --country "$country" || true
    elif [ ${#SEG_ARGS[@]} -eq 0 ]; then
        python -m src.main --country "$country" "${extra[@]}" || true
    elif [ ${#extra[@]} -eq 0 ]; then
        python -m src.main --country "$country" "${SEG_ARGS[@]}" || true
    else
        python -m src.main --country "$country" "${SEG_ARGS[@]}" "${extra[@]}" || true
    fi
}

echo "=== Norway ==="
run_country NO
echo "=== Finland ==="
run_country FI
if [ "$se_ok" = true ]; then
    echo "=== Sweden ==="
    run_country SE
fi
echo "=== Denmark ==="
run_country DK

echo
echo "=== Output ==="
ls -la output/ || true
echo
echo "Row counts:"
for f in output/*.csv; do
    [ -f "$f" ] || continue
    n=$(( $(wc -l < "$f") - 1 ))
    printf "  %-50s %6d rows\n" "$f" "$n"
done
