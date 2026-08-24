$ErrorActionPreference = "Stop"

function Assert-NativeSuccess([string]$Step) {
    if ($LASTEXITCODE -ne 0) {
        throw "$Step failed with exit code $LASTEXITCODE."
    }
}

$repository = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$runtimeDirectory = Join-Path $repository "runtime\local"
$logDirectory = Join-Path $runtimeDirectory "logs"
New-Item -ItemType Directory -Force -Path $logDirectory | Out-Null

Set-Location -LiteralPath $repository
if (-not (Test-Path -LiteralPath ".env")) {
    Copy-Item -LiteralPath ".env.example" -Destination ".env"
}
if (-not (Test-Path -LiteralPath ".venv\Scripts\python.exe")) {
    $systemPython = (Get-Command python -ErrorAction Stop).Source
    & $systemPython -m venv .venv
}
$python = (Resolve-Path ".venv\Scripts\python.exe").Path
& $python -m pip install --upgrade pip
Assert-NativeSuccess "pip upgrade"
& $python -m pip install -r requirements-lock.txt
Assert-NativeSuccess "locked Python dependency install"
& $python -m pip install --no-deps -e .
Assert-NativeSuccess "local project install"
npm ci --ignore-scripts
Assert-NativeSuccess "locked Node dependency install"
npm run infra:up
Assert-NativeSuccess "Compose infrastructure start"
& $python scripts\bootstrap_database.py
Assert-NativeSuccess "database migration and seed"

function Start-LocalProcess {
    param(
        [string]$Name,
        [string]$FilePath,
        [string[]]$ArgumentList
    )
    $stdout = Join-Path $logDirectory "$Name.out.log"
    $stderr = Join-Path $logDirectory "$Name.err.log"
    $process = Start-Process -FilePath $FilePath -ArgumentList $ArgumentList `
        -WorkingDirectory $repository -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $stdout -RedirectStandardError $stderr
    return [ordered]@{
        name = $Name
        pid = $process.Id
        started_at_utc = $process.StartTime.ToUniversalTime().ToString("O")
        executable = $process.Path
    }
}

$npm = (Get-Command npm.cmd -ErrorAction Stop).Source
$processes = @()
$processFile = Join-Path $runtimeDirectory "processes.json"
try {
    $processes = @(
        (Start-LocalProcess -Name "api" -FilePath $python -ArgumentList @(
            "-m", "uvicorn", "promotion_gateway.app:create_app", "--factory",
            "--host", "127.0.0.1", "--port", "8000"
        )),
        (Start-LocalProcess -Name "web" -FilePath $npm -ArgumentList @("run", "dev:web")),
        (Start-LocalProcess -Name "worker" -FilePath $npm -ArgumentList @("run", "dev:worker")),
        (Start-LocalProcess -Name "beat" -FilePath $npm -ArgumentList @("run", "dev:beat")),
        (Start-LocalProcess -Name "consumer" -FilePath $npm -ArgumentList @("run", "dev:consumer"))
    )
    $processes | ConvertTo-Json | Set-Content -LiteralPath $processFile -Encoding utf8

    $deadline = (Get-Date).AddSeconds(60)
    do {
        try {
            $health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/health" -TimeoutSec 2
        } catch {
            $health = $null
            Start-Sleep -Milliseconds 500
        }
    } until ($null -ne $health -or (Get-Date) -gt $deadline)
    if ($null -eq $health) {
        throw "The API did not become healthy. Inspect runtime/local/logs/api.err.log."
    }
} catch {
    foreach ($entry in $processes) {
        $started = Get-Process -Id ([int]$entry.pid) -ErrorAction SilentlyContinue
        if ($null -ne $started) { Stop-Process -Id $started.Id -Force }
    }
    if (Test-Path -LiteralPath $processFile) { Remove-Item -LiteralPath $processFile }
    docker compose --env-file .env -f infrastructure/compose/docker-compose.yml down
    throw
}

Write-Host "Promotion Evidence Platform is running."
Write-Host "Web: http://127.0.0.1:5173"
Write-Host "API: http://127.0.0.1:8000/api/docs"
Write-Host "Stop: powershell -ExecutionPolicy Bypass -File scripts\stop_local.ps1"
