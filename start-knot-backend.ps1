<#
Starts the KNOT backend the same way every time.

  .\start-knot-backend.ps1               check the database, then start on 127.0.0.1:8000
  .\start-knot-backend.ps1 -CheckOnly    check the database and stop (add -Full for the integrity checks)
  npm run backend                        the same start, from any terminal in the project folder

The database and evidence folder are read from backend\.env and set for this process, so a variable left in the
terminal cannot point the backend somewhere else. The database is checked read-only before the start: it must
exist and be at the migration revision the code requires. Nothing is created, migrated or changed here.
#>
param([int]$Port = 8000, [switch]$CheckOnly, [switch]$Full)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$backend = Join-Path $root "backend"
$python = Join-Path $backend ".venv\Scripts\python.exe"
$envFile = Join-Path $backend ".env"

function Stop-WithMessage([string]$message) {
    Write-Host ""
    Write-Host "KNOT backend not started: $message" -ForegroundColor Red
    exit 1
}

if (-not (Test-Path $python)) { Stop-WithMessage "the virtual environment is missing ($python). Create it as described in backend\README.md." }
if (-not (Test-Path $envFile)) { Stop-WithMessage "backend\.env is missing. Copy backend\.env.example to backend\.env and set KNOT_DATABASE_URL." }

# Settings of backend\.env become this process's environment (they win over anything left in the terminal).
foreach ($line in Get-Content $envFile) {
    if ($line -match '^\s*([A-Z][A-Z0-9_]*)\s*=\s*(.*?)\s*$') {
        [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], "Process")
    }
}
if (-not $env:KNOT_DATABASE_URL) { Stop-WithMessage "KNOT_DATABASE_URL is not set in backend\.env." }

Set-Location $backend
Write-Host "KNOT backend" -ForegroundColor Cyan
Write-Host "  Python:                 $python"
Write-Host "  Evidence folder:        $(if ($env:KNOT_EVIDENCE_DIR) { $env:KNOT_EVIDENCE_DIR } else { 'default (backend\data\evidence)' })"

$checkArgs = @("-m", "app.db.check")
if ($Full) { $checkArgs += "--full" }
& $python @checkArgs
if ($LASTEXITCODE -ne 0) { Stop-WithMessage "the database check failed (see above). Nothing was changed." }
if ($CheckOnly) { exit 0 }

# One backend only: if the port is taken, say by what, and whether it already serves this database.
$listener = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue | Select-Object -First 1
if ($listener) {
    $owner = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
    Write-Host ""
    Write-Host "Port $Port is already in use by process $($listener.OwningProcess): $($owner.CommandLine)" -ForegroundColor Yellow
    try {
        $running = Invoke-RestMethod "http://127.0.0.1:$Port/api/diagnostics/database" -TimeoutSec 10
        $wanted = (& $python -m app.db.check --json | ConvertFrom-Json).database
        if ($running.database -eq $wanted -and $running.ready) {
            Write-Host "It is a KNOT backend on the same database (revision $($running.revision)). Use it; no second backend was started." -ForegroundColor Green
            exit 0
        }
        Write-Host "It is a KNOT backend on a DIFFERENT database: $($running.database) (revision $($running.revision))." -ForegroundColor Red
    } catch {
        Write-Host "It did not answer the KNOT diagnostic, so it is not a current KNOT backend." -ForegroundColor Red
    }
    Stop-WithMessage "stop that process yourself if it is no longer needed, then start again. Nothing was stopped."
}

Write-Host ""
Write-Host "Starting on http://127.0.0.1:$Port  (Ctrl+C to stop)" -ForegroundColor Cyan
& $python -m uvicorn app.main:app --host 127.0.0.1 --port $Port
exit $LASTEXITCODE
