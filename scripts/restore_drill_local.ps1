param(
    [Parameter(Mandatory = $true)]
    [string]$BackupDirectory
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
$backupPath = (Resolve-Path $BackupDirectory).Path
$databaseDump = Join-Path $backupPath "promotion.dump"
$bundleManifest = Join-Path $backupPath "bundle-manifest.json"
$backupState = Join-Path $backupPath "BACKUP_STATE"
$composeFile = Join-Path $repoRoot "infrastructure\compose\docker-compose.yml"
$envFile = Join-Path $repoRoot ".env"
if (-not (Test-Path -LiteralPath $databaseDump -PathType Leaf)) { throw "Database dump is missing." }
if (-not (Test-Path -LiteralPath $bundleManifest -PathType Leaf)) { throw "Bundle manifest is missing." }
if (-not (Test-Path -LiteralPath $backupState -PathType Leaf) -or `
    (Get-Content -LiteralPath $backupState -Raw).Trim() -ne "COMPLETE") {
    throw "Backup is not marked COMPLETE."
}

$manifest = Get-Content -LiteralPath $bundleManifest -Raw | ConvertFrom-Json
foreach ($entry in $manifest.files) {
    $target = [System.IO.Path]::GetFullPath((Join-Path $backupPath $entry.path))
    if (-not $target.StartsWith($backupPath + [System.IO.Path]::DirectorySeparatorChar)) {
        throw "Backup manifest path escapes the selected directory."
    }
    $actual = Get-Sha256Hex $target
    if ($actual -ne $entry.sha256) { throw "Bundle checksum mismatch: $($entry.path)" }
}

$suffix = [Guid]::NewGuid().ToString("N").Substring(0, 12)
$databaseName = "promotion_restore_verify_$suffix"
if ($databaseName -notmatch '^promotion_restore_verify_[a-f0-9]{12}$') {
    throw "Generated restore database failed its safety invariant."
}
$containerDump = "/tmp/$databaseName.dump"
$containerId = (docker compose --env-file $envFile -f $composeFile ps -q postgres).Trim()
if (-not $containerId) { throw "PostgreSQL container is not running." }

try {
    docker compose --env-file $envFile -f $composeFile exec -T postgres createdb `
        --username=promotion_app $databaseName
    if ($LASTEXITCODE -ne 0) { throw "Creating the isolated restore database failed." }
    docker cp $databaseDump "${containerId}:$containerDump"
    if ($LASTEXITCODE -ne 0) { throw "Copying the restore dump failed." }
    docker compose --env-file $envFile -f $composeFile exec -T postgres pg_restore `
        --username=promotion_app --dbname=$databaseName --exit-on-error `
        --no-owner --no-privileges $containerDump
    if ($LASTEXITCODE -ne 0) { throw "Database restore failed." }
    $migration = docker compose --env-file $envFile -f $composeFile exec -T postgres `
        psql --username=promotion_app --dbname=$databaseName --tuples-only --no-align `
        --command "SELECT version_num FROM alembic_version;"
    if ($LASTEXITCODE -ne 0 -or $migration.Trim() -ne "0013_kafka") {
        throw "Restored database is not at migration 0013_kafka."
    }
    Write-Output "Database restore drill passed at migration $($migration.Trim())."
    & (Join-Path $repoRoot ".venv\Scripts\python.exe") `
        (Join-Path $repoRoot "scripts\object_backup.py") drill `
        --path (Join-Path $backupPath "object-storage")
    if ($LASTEXITCODE -ne 0) { throw "Object restore drill failed." }
}
finally {
    if ($databaseName -notmatch '^promotion_restore_verify_[a-f0-9]{12}$') {
        throw "Refusing cleanup outside a generated restore database."
    }
    docker compose --env-file $envFile -f $composeFile exec -T postgres `
        dropdb --username=promotion_app --if-exists $databaseName 2>$null
    docker compose --env-file $envFile -f $composeFile exec -T postgres `
        rm -f -- $containerDump 2>$null
}
