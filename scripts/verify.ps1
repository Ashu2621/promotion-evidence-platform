$ErrorActionPreference = "Stop"

function Assert-NativeSuccess([string]$Step) {
    if ($LASTEXITCODE -ne 0) {
        throw "$Step failed with exit code $LASTEXITCODE."
    }
}

$bundledPython = "C:\Users\as576\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
$python = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { $bundledPython }

& $python -m compileall -q services packages tests
Assert-NativeSuccess "Python compilation"
if (Test-Path ".venv\Scripts\ruff.exe") {
    & $python -m ruff check .
    Assert-NativeSuccess "Ruff"
}
if (Test-Path ".venv\Scripts\mypy.exe") {
    & $python -m mypy services packages tests
    Assert-NativeSuccess "Mypy"
}
if (Test-Path ".venv\Scripts\bandit.exe") {
    & $python -m bandit -c pyproject.toml -r services packages scripts -q
    Assert-NativeSuccess "Bandit"
}
if (Test-Path ".venv\Scripts\pip-audit.exe") {
    & $python scripts\audit_dependencies.py
    Assert-NativeSuccess "Python dependency audit"
}
& $python -m pip check
Assert-NativeSuccess "Python dependency consistency"
& $python scripts\check_secrets.py
Assert-NativeSuccess "Secret scan"

npm run infra:up
Assert-NativeSuccess "Compose infrastructure"
if (Test-Path ".venv\Scripts\alembic.exe") {
    & $python scripts\bootstrap_database.py
    Assert-NativeSuccess "Database migration and seed"
}
if (Test-Path ".venv\Scripts\pytest.exe") {
    & $python -m pytest -m "not live" -W error
    Assert-NativeSuccess "Pytest"
}

npm run typecheck
Assert-NativeSuccess "TypeScript type check"
npm test
Assert-NativeSuccess "Frontend tests"
npm run build
Assert-NativeSuccess "Frontend builds"
npm audit --audit-level=high
Assert-NativeSuccess "NPM audit"

docker compose --env-file .env -f infrastructure/compose/docker-compose.yml config --quiet
Assert-NativeSuccess "Compose configuration"
$rendered = kubectl kustomize infrastructure/kubernetes/base
Assert-NativeSuccess "Kubernetes render"
if (-not $rendered) { throw "Kubernetes manifests rendered empty output." }
$rendered | & $python -c "import sys,yaml; docs=list(yaml.safe_load_all(sys.stdin)); assert len(docs)==24 and all(isinstance(item,dict) for item in docs); print('Kubernetes manifests: 24 valid YAML documents')"
Assert-NativeSuccess "Kubernetes YAML validation"
git diff --check
Assert-NativeSuccess "Git whitespace check"
