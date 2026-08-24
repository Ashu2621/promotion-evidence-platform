$ErrorActionPreference = "Stop"

$repository = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$processFile = Join-Path $repository "runtime\local\processes.json"
if (Test-Path -LiteralPath $processFile) {
    $entries = Get-Content -LiteralPath $processFile -Raw | ConvertFrom-Json
    foreach ($entry in $entries) {
        $process = Get-Process -Id ([int]$entry.pid) -ErrorAction SilentlyContinue
        if ($null -ne $process) {
            $expectedStart = [DateTimeOffset]::Parse([string]$entry.started_at_utc).UtcDateTime
            $actualStart = $process.StartTime.ToUniversalTime()
            $sameStart = [Math]::Abs(($actualStart - $expectedStart).TotalSeconds) -lt 2
            $sameExecutable = [string]::IsNullOrWhiteSpace([string]$entry.executable) -or
                $process.Path -eq [string]$entry.executable
            if ($sameStart -and $sameExecutable) {
                Stop-Process -Id $process.Id
            } else {
                Write-Warning "Skipped stale PID $($entry.pid) for $($entry.name)."
            }
        }
    }
    Remove-Item -LiteralPath $processFile
}
Set-Location -LiteralPath $repository
docker compose --env-file .env -f infrastructure/compose/docker-compose.yml down
Write-Host "Local application processes and Compose dependencies stopped."
