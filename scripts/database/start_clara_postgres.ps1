<#
.SYNOPSIS
Safely starts or verifies the dedicated local CLARA PostgreSQL 16 cluster on 127.0.0.1:5433
without modifying the default Windows PostgreSQL service on port 5432 or any clinical data.
#>

param(
    [string]$PgBin = "C:\Program Files\PostgreSQL\16\bin",
    [string]$DataDir = (Join-Path $env:USERPROFILE ".clara_pgdata"),
    [int]$Port = 5433,
    [string]$DbHost = "127.0.0.1"
)

$ErrorActionPreference = "Stop"
$pgIsReady = Join-Path $PgBin "pg_isready.exe"
$pgCtl = Join-Path $PgBin "pg_ctl.exe"
$logFile = Join-Path $DataDir "postgres.log"
$pidFile = Join-Path $DataDir "postmaster.pid"

if (-not (Test-Path $DataDir)) {
    Write-Error "CLARA PostgreSQL data directory not found at: $DataDir"
    exit 1
}

& $pgIsReady -h $DbHost -p $Port -d clara_db -U clara_user
if ($LASTEXITCODE -eq 0) {
    Write-Output "CLARA PostgreSQL cluster is already accepting connections at ${DbHost}:${Port}."
    exit 0
}

# Clean up stale postmaster.pid only if the recorded PID is no longer running
if (Test-Path $pidFile) {
    $oldPid = (Get-Content $pidFile -First 1).Trim()
    if ($oldPid -match '^\d+$' -and -not (Get-Process -Id ([int]$oldPid) -ErrorAction SilentlyContinue)) {
        Write-Output "Removing stale postmaster.pid (inactive PID $oldPid)..."
        Remove-Item $pidFile -Force
    }
}

Write-Output "Starting CLARA PostgreSQL 16 cluster on ${DbHost}:${Port}..."
& $pgCtl start -D $DataDir -l $logFile -o "-p $Port -h $DbHost" -w
if ($LASTEXITCODE -ne 0) {
    Write-Error "Failed to start CLARA PostgreSQL cluster. Inspect $logFile for details."
    exit $LASTEXITCODE
}

& $pgIsReady -h $DbHost -p $Port -d clara_db -U clara_user
exit $LASTEXITCODE
