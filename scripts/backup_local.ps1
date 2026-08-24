param(
    [string]$OutputRoot = ".data\backups"
)

$ErrorActionPreference = "Stop"

function Get-Sha256Hex([string]$Path) {
    $stream = [System.IO.File]::OpenRead($Path)
    try {
        $algorithm = [System.Security.Cryptography.SHA256]::Create()
        try {
            $digest = $algorithm.ComputeHash($stream)
        }
        finally {
            $algorithm.Dispose()
        }
    }
    finally {
        $stream.Dispose()
    }
    return ([System.BitConverter]::ToString($digest)).Replace("-", "").ToLowerInvariant()
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$composeFile = Join-Path $repoRoot "infrastructure\compose\docker-compose.yml"
$envFile = Join-Path $repoRoot ".env"
$timestamp = [DateTime]::UtcNow.ToString("yyyyMMddTHHmmssZ")
$backupRoot = if ([System.IO.Path]::IsPathRooted($OutputRoot)) {
    [System.IO.Path]::GetFullPath($OutputRoot)
}
else {
    [System.IO.Path]::GetFullPath((Join-Path $repoRoot $OutputRoot))
}
$backupDirectory = Join-Path $backupRoot $timestamp
$databaseDump = Join-Path $backupDirectory "promotion.dump"
$containerDump = "/tmp/promotion-$timestamp.dump"

New-Item -ItemType Directory -Path $backupDirectory -ErrorAction Stop | Out-Null
Set-Content -LiteralPath (Join-Path $backupDirectory "BACKUP_STATE") `
    -Value "INCOMPLETE" -Encoding ascii
$containerId = (docker compose --env-file $envFile -f $composeFile ps -q postgres).Trim()
if (-not $containerId) { throw "PostgreSQL container is not running." }

try {
    docker compose --env-file $envFile -f $composeFile exec -T postgres pg_dump `
        --username=promotion_app --dbname=promotion --format=custom --compress=9 `
        --no-owner --no-privileges --file=$containerDump
    if ($LASTEXITCODE -ne 0) { throw "pg_dump failed." }
    docker cp "${containerId}:$containerDump" $databaseDump
    if ($LASTEXITCODE -ne 0) { throw "Copying the database dump failed." }
}
finally {
    docker compose --env-file $envFile -f $composeFile exec -T postgres `
        rm -f -- $containerDump 2>$null
}

& (Join-Path $repoRoot ".venv\Scripts\python.exe") `
    (Join-Path $repoRoot "scripts\object_backup.py") backup `
    --path (Join-Path $backupDirectory "object-storage")
if ($LASTEXITCODE -ne 0) { throw "Object backup failed." }

$hashes = Get-ChildItem -Path $backupDirectory -File -Recurse |
    Where-Object { $_.Name -ne "BACKUP_STATE" } |
    ForEach-Object {
    $relative = $_.FullName.Substring($backupDirectory.Length).TrimStart("\")
    [pscustomobject]@{
        path = $relative.Replace("\", "/")
        sha256 = Get-Sha256Hex $_.FullName
        size = $_.Length
    }
}
$bundle = [ordered]@{
    schema_version = 1
    created_at = (Get-Date).ToUniversalTime().ToString("o")
    files = @($hashes)
}
$bundle | ConvertTo-Json -Depth 5 | Set-Content `
    -LiteralPath (Join-Path $backupDirectory "bundle-manifest.json") -Encoding utf8
Set-Content -LiteralPath (Join-Path $backupDirectory "BACKUP_STATE") `
    -Value "COMPLETE" -Encoding ascii
Write-Output "Backup complete: $backupDirectory"
