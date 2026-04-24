# End-to-end Nordic scrape + combine — Windows PowerShell port of run_all.sh.
#
# Usage (from PowerShell in the repo root):
#     .\run_all.ps1
#
# If PowerShell blocks execution with "running scripts is disabled on this system",
# run this once in an elevated PowerShell window:
#     Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
#
# Prereqs (one-time):
#   1. python -m venv .venv ; .\.venv\Scripts\Activate.ps1 ; pip install -r requirements.txt
#   2. Copy .env.example to .env and fill in DK_DATAFORDELER_USER + DK_DATAFORDELER_API_KEY.
#   3. (Optional) Drop Swedish bulk .txt files into data\.
#   4. Whitelist this PC's public IP on your Datafordeler IT-system.

$ErrorActionPreference = "Continue"   # don't halt on a single-country failure
Set-Location -Path $PSScriptRoot

# --- Python interpreter ---------------------------------------------------
if (Test-Path ".\.venv\Scripts\python.exe") {
    $py = ".\.venv\Scripts\python.exe"
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $py = "python"
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    $py = "py"
} else {
    Write-Host "ERROR: No Python found. Install Python 3.11+ from python.org and re-run." -ForegroundColor Red
    exit 1
}
Write-Host "Using Python: $py"

# --- .env -----------------------------------------------------------------
if (-not (Test-Path ".env")) {
    Write-Host "WARNING: .env not found. Copying .env.example -> .env. Edit it with your Datafordeler creds." -ForegroundColor Yellow
    Copy-Item .env.example .env
}

# Parse .env into the current process environment so src.main sees DK_DATAFORDELER_*.
Get-Content .env | ForEach-Object {
    $line = $_.Trim()
    if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
        $k, $v = $line.Split("=", 2)
        $v = $v.Trim().Trim('"').Trim("'")
        [Environment]::SetEnvironmentVariable($k.Trim(), $v, "Process")
    }
}

if (-not $env:DK_DATAFORDELER_API_KEY) {
    Write-Host "INFO: DK_DATAFORDELER_API_KEY not set - DK will use cvrapi.dk fallback (limited, daily quota)." -ForegroundColor Yellow
}

# --- Sweden bulk files ----------------------------------------------------
$seFiles = @()
$seFiles += Get-ChildItem -Path "data" -Filter "scb_bulkfil*.txt" -ErrorAction SilentlyContinue
$seFiles += Get-ChildItem -Path "data" -Filter "bolagsverket_bulkfil*.txt" -ErrorAction SilentlyContinue
$haveSe = $seFiles.Count -gt 0
if (-not $haveSe) {
    Write-Host "WARNING: No Swedish bulk files in data\. SE scrape will be skipped." -ForegroundColor Yellow
    Write-Host "  Download from https://bolagsverket.se/apierochoppnadata/ and unzip into data\."
}

# --- Scrape ---------------------------------------------------------------
$logLevel = if ($env:LOG_LEVEL) { $env:LOG_LEVEL } else { "INFO" }

Write-Host ""
Write-Host "=== Norway (brreg) ===" -ForegroundColor Cyan
& $py -m src.main --country NO --log-level $logLevel

Write-Host ""
Write-Host "=== Finland (PRH) ===" -ForegroundColor Cyan
& $py -m src.main --country FI --log-level $logLevel

Write-Host ""
Write-Host "=== Denmark (Datafordeler or cvrapi.dk fallback) ===" -ForegroundColor Cyan
& $py -m src.main --country DK --log-level $logLevel

if ($haveSe) {
    Write-Host ""
    Write-Host "=== Sweden (SCB + Bolagsverket bulk) ===" -ForegroundColor Cyan
    & $py -m src.main --country SE --log-level $logLevel
}

# --- Combine --------------------------------------------------------------
Write-Host ""
Write-Host "=== Combining into output\nordics_combined.xlsx ===" -ForegroundColor Cyan
& $py src\combine_to_xlsx.py

Write-Host ""
Write-Host "Done. Open output\nordics_combined.xlsx" -ForegroundColor Green
