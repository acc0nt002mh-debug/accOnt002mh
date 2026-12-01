$ErrorActionPreference = 'Stop'

$repositoryRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$python = Join-Path $repositoryRoot 'backend/.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    Write-Error 'The backend virtual environment is missing. Create it before checking API drift.'
    exit 1
}

Push-Location $repositoryRoot
try {
    & $python 'backend/scripts/export_openapi.py'
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }

    git diff --exit-code HEAD -- 'backend/openapi/openapi.json'
    $openApiDrift = $LASTEXITCODE -ne 0

    Push-Location (Join-Path $repositoryRoot 'frontend')
    try {
        npm run check:api
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }
    }
    finally {
        Pop-Location
    }

    if ($openApiDrift) {
        Write-Output 'OpenAPI snapshot drift detected; review the working-tree diff.'
        exit 1
    }

    Write-Output 'OpenAPI snapshot and generated TypeScript are up to date.'
}
finally {
    Pop-Location
}
