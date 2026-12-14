# Windows development setup

This guide starts the current local application, API, and durable job worker. Dataset conversion is local and bounded-memory; the planner is deterministic and proposal-only. This guide does not claim measured support for the 1.5 GB acceptance target.

## Requirements and version evidence

- Windows PowerShell.
- Python 3.11.x. `backend/pyproject.toml` permits `>=3.11,<3.12`; Python 3.11.9 was observed in the development environment.
- Node.js 24.x and npm 11.x are the verified frontend baseline; the inspected environment reported Node 24.21.0 and npm 11.19.0. `package.json` does not pin Node or npm.

The backend manifest pins direct dependencies but the repository has no Python lockfile, so transitive Python versions can vary. The frontend includes `package-lock.json`; use `npm ci` to install its locked dependency tree.

## Install dependencies

Run from the repository root:

```powershell
py -3.11 -m venv backend\.venv
Set-Location backend
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
Set-Location ..
npm --prefix frontend ci
```

The Python install uses the direct runtime and development dependencies declared in `backend/pyproject.toml`. No separate requirements file or Python lockfile exists.

## Start the local application

Use three PowerShell terminals. Choose a new, empty workspace directory under `$env:TEMP` for each isolated run. Never point `XADB_WORKSPACE_DIR` at a protected or repository `backend/data` directory. Reuse the exact same workspace path in all three terminals.

**Terminal 1 — backend**, from the repository root:

```powershell
$env:XADB_HOST = '127.0.0.1'
$env:XADB_PORT = '18441'
$env:XADB_ALLOWED_ORIGINS = 'http://127.0.0.1:5262'
$env:XADB_WORKSPACE_DIR = 'C:\path\to\new\isolated\workspace'
Set-Location backend
.\.venv\Scripts\python.exe -m app.main
```

The backend binds only to `127.0.0.1:18441`. `XADB_WORKSPACE_DIR` is required for safe local development because the application otherwise defaults to a repository-relative `data` directory. The backend does not start Vite or the job worker.

**Terminal 2 — durable job worker**, from the repository root, using the same environment values:

```powershell
$env:XADB_HOST = '127.0.0.1'
$env:XADB_PORT = '18441'
$env:XADB_ALLOWED_ORIGINS = 'http://127.0.0.1:5262'
$env:XADB_WORKSPACE_DIR = 'C:\path\to\new\isolated\workspace'
Set-Location backend
.\.venv\Scripts\python.exe -m app.jobs.runner
```

This supervised process executes queued source-upload and source-conversion Jobs. Jobs remain queued until a worker is running.

**Terminal 3 — frontend**, from the repository root:

```powershell
npm --prefix frontend run dev
```

Vite binds strictly to `127.0.0.1:5262` and proxies `/api` only to `http://127.0.0.1:18441`. It fails if the fixed port is occupied. Open `http://127.0.0.1:5262/`. Backend diagnostics are available at:

- `http://127.0.0.1:5262/` — frontend.
- `http://127.0.0.1:18441/api/v1/health` — health API.
- `http://127.0.0.1:18441/api/v1/system/info` — system-information API.
- `http://127.0.0.1:18441/docs` — interactive API docs in development mode only.

Before every launch, inspect listener ownership. Reuse a listener only after verifying its executable, command line, working directory, and workspace. Never stop an unknown process or choose a fallback port. Do not enable permissive CORS to work around an Origin mismatch.

For `XADB_ENV=prod`, the backend launcher logs the configured backend origin. The production SPA serving/packaging path is not implemented in the current foundation; this URL is not a claim that the complete product can be launched in production mode.

## Validation commands

From the repository root:

```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
.\.venv\Scripts\mypy.exe app
.\.venv\Scripts\lint-imports.exe
.\.venv\Scripts\python.exe -m pip check
Pop-Location

npm --prefix frontend run lint
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
git diff --check
```

## OpenAPI contract export and drift check

Run from the repository root after creating the backend virtual environment and installing frontend packages:

```powershell
.\backend\.venv\Scripts\python.exe .\backend\scripts\export_openapi.py
npm --prefix frontend run gen:api
.\backend\scripts\check-api-contract.ps1
```

The exporter builds the schema from the actual FastAPI application. The frontend generator writes `frontend/src/api/generated/schema.d.ts` from `backend/openapi/openapi.json`. The drift script re-exports both artifacts and compares them with the committed files; a nonzero exit means review the generated diff.

## Verification note

Interpreter versions, manifest/lockfile versions, script names, file paths, ports, and proxy settings were checked against the current repository during P0-6. The commands above are present in the manifests or refer to existing scripts. Creating a new virtual environment, reinstalling dependencies, and starting both servers were not rerun as part of this documentation-only phase.
