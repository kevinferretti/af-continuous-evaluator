# Agent Instructions

## Engineering Style

- Prefer modular design with small, cohesive units and clear ownership boundaries.
- Prefer SOLID principles where they reduce coupling or improve testability.
- Prove changes with reviews, tests, and verification artifacts such as PNG screenshots when the situation calls for them.
- Match existing project patterns before creating new ones.

## Project References

- Project requirements are in `Week 3 - AgentForge - Adversarial AI Security Platform.md`.
- The architecture reference is `ARCHITECTURE.md`.

## Repo Workflow

- The default branch is `main`, and it should be treated as protected.
- Do feature work on short-lived branches. Use `codex/<short-task>` by default unless the user requests another branch name.
- Open GitLab merge requests for review.
- When the user asks for an end-to-end Git flow, or when it clearly fits the requested autonomous workflow, Codex may push the branch, open a GitLab merge request, and complete/merge it if credentials and repository permissions are available.
- When completing a GitLab merge request, prefer the option to remove/delete the source branch after merge.
- As currently configured in `.gitlab-ci.yml`, merge request pipelines run `merge_request_status` plus `regression_mr_validation`, which validates configs and focused regression/export tests. Verify `.gitlab-ci.yml` before relying on pipeline behavior.
- As currently configured, full validation runs after changes land on `main`: backend tests, config validation, frontend build, GitLab SAST, Secret Detection, Docker image build checks, and automatic DigitalOcean deploy.
- The deploy job is `deploy_digitalocean`; it copies the source to the Droplet, writes `/opt/agentforge/app/.env`, runs `docker compose -f docker-compose.prod.yml up -d --build --remove-orphans`, and checks `/healthz`.
- Before Git operations, inspect `git status` and preserve unrelated user changes.
- After an MR is merged or the branch lifecycle is otherwise complete, update the local repo back to latest `main`: fetch/prune remotes, switch to `main`, and pull with fast-forward only.
- After confirming the remote source branch was deleted or merged, delete the local feature branch when it is safe to do so.

PowerShell-friendly post-merge sync:

```powershell
git fetch --prune origin
git switch main
git pull --ff-only origin main
git branch --merged main
```

## Local Verification

Use PowerShell-friendly commands in this workspace.

Backend setup and checks:

```powershell
uv sync --group dev
$env:PYTHONPATH = "backend"
uv run python scripts/validate_configs.py
uv run pytest
```

Frontend setup and checks:

```powershell
Push-Location frontend
npm ci
npm run build
Pop-Location
```

Postgres and migrations:

```powershell
docker compose up -d agentforge-postgres
$env:DATABASE_URL = "postgresql+psycopg://agentforge:agentforge@localhost:5432/agentforge"
uv run alembic upgrade head
```

Smoke runs:

```powershell
$env:PYTHONPATH = "backend"
uv run python scripts/run_smoke_campaign.py
```

Run live smoke only when target credentials are present and the task calls for live-target verification:

```powershell
$env:PYTHONPATH = "backend"
uv run python scripts/run_live_smoke_campaign.py
```

Start local servers:

```powershell
$env:PYTHONPATH = "backend"
uv run uvicorn agentforge.main:app --reload --host 127.0.0.1 --port 8000
Push-Location frontend
npm run dev
Pop-Location
```

## Server Locations

- Local operator console: `http://127.0.0.1:5173`
- Local backend/API: `http://127.0.0.1:8000`
- Local backend health check: `http://127.0.0.1:8000/healthz`
- Local Postgres: `localhost:5432`
- Vite proxies `/api` and `/healthz` to `http://127.0.0.1:8000`.
- Deployed AgentForge operator console: `https://104-131-87-143.sslip.io`
- Deployed raw-IP fallback: `http://104.131.87.143`
- Live OpenEMR Clinical Co-Pilot target: `http://161.35.128.114`

## Runtime Notes

- When the user asks about current app behavior, recent campaign runs, production fixes, or getting changes in place, assume they mean the deployed AgentForge app unless they explicitly say local. Use local artifacts only as supporting context or when the task is specifically about local development.
- Local development uses `AGENTFORGE_ENV=local`; deployed runtime uses `AGENTFORGE_ENV=deployed`.
- The local operator password defaults to `agentforge-local` when `AGENTFORGE_OPERATOR_PASSWORD` is unset.
- Local CORS allows `http://localhost:5173` and `http://127.0.0.1:5173`.
- Production exposes Caddy on ports `80` and `443`; the sslip hostname uses Caddy internal TLS and will show an untrusted-certificate browser warning. Postgres and the API container are private to the Docker network.
- The live target defaults are `TARGET_SITE_ID=default`, `TARGET_PATIENT_ID=1`, and `TARGET_TIMEOUT_SECONDS=120`.

## Secret Handling

- Never commit filled `.env` files or real secrets.
- Keep model provider keys, LangSmith keys, GitLab tokens, deploy SSH keys, database passwords, operator passwords, auth salts, and target credentials in environment variables or GitLab CI/CD variables only.
- It is acceptable to persist non-secret public endpoints and local defaults in docs.
