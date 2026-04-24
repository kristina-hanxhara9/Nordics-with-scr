# Scrape ONLY Denmark + rebuild the combined xlsx from whatever CSVs are
# in output\. Use this when NO/FI/SE CSVs are already present (pulled from
# git) and you only need to refresh DK on this machine.
#
#     .\run_dk.ps1

$ErrorActionPreference = "Continue"
Set-Location -Path $PSScriptRoot

if (Test-Path ".\.venv\Scripts\python.exe") {
    $py = ".\.venv\Scripts\python.exe"
} else {
    $py = "python"
}

# Load .env into the process env so src.main picks up Datafordeler creds.
if (Test-Path ".env") {
    Get-Content .env | ForEach-Object {
        $line = $_.Trim()
        if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
            $k, $v = $line.Split("=", 2)
            [Environment]::SetEnvironmentVariable($k.Trim(), $v.Trim().Trim('"').Trim("'"), "Process")
        }
    }
}

Write-Host "=== Denmark (Datafordeler) ===" -ForegroundColor Cyan
& $py -m src.main --country DK --log-level INFO

Write-Host ""
Write-Host "=== Rebuilding output\nordics_combined.xlsx ===" -ForegroundColor Cyan
& $py src\combine_to_xlsx.py

Write-Host ""
Write-Host "Done. Open output\nordics_combined.xlsx" -ForegroundColor Green
