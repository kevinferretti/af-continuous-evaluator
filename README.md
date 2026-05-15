# AgentForge Continuous Evaluator

AgentForge is a multi-agent adversarial evaluation platform for AI-assisted healthcare workflows. The first target is the OpenEMR Clinical Co-Pilot from Weeks 1 and 2: an authenticated chatbot workflow that summarizes patient context, handles follow-up questions, ingests bounded clinical documents, and cites source-grounded evidence.

The platform is designed to continuously discover, evaluate, document, and regression-test adversarial failures such as prompt injection, PHI exfiltration, state corruption, tool misuse, cost amplification, and role-boundary bypasses.

## Current Status

The runnable AgentForge v1 scaffold has landed. It implements the `ARCHITECTURE.md` boundaries as a local, testable vertical slice:

- FastAPI backend with typed campaign, eval, finding, report, regression, artifact, and cost models.
- LangGraph-routed Orchestrator, Red Team, Judge, and Documentation roles. The architecture now treats Orchestrator, Red Team, Judge, and Documentation as model-backed roles that block rather than silently substituting fake agent output when model execution is unavailable.
- Deterministic Target Runner, OpenEMR Clinical Co-Pilot adapter contract, redactor, artifact hashing, stop policy, and dedupe.
- Staged Orchestrator autonomy by campaign type: narrow smoke decisions, exact-first regression validation, traceable demo prioritization, and deeper exploration with non-executing hypothesis recommendations.
- Versioned configs for environments, targets, campaign presets, model profiles, attack registry, mutation strategies, and judge rubrics.
- Initial `evals/` seed suite with 18 Clinical Co-Pilot evals across the required categories, including 14 API-lane and 4 browser-lane cases.
- React/TypeScript operator console with Campaigns, Run Detail, Findings Review, Regression Suite, Reports, and Settings screens.
- SQLAlchemy-backed Postgres runtime state plus Alembic migrations.
- GitLab CI jobs for merge-request regression validation, backend tests, config validation, frontend build, Docker build check, SAST, secret detection, and automatic DigitalOcean deployment.

Local execution can use synthetic target mode for adapter and UI development, but model-backed campaign presets still require configured model provider keys. Deployed mode selects the live OpenEMR adapter, authenticates to the public Clinical Co-Pilot target, runs the selected preset against the deployed module endpoints, uploads configured document fixtures when an eval requires them, and blocks rather than recording mock coverage when target credentials or model providers are missing.

Current source-of-truth docs:

- [Week 3 - AgentForge - Adversarial AI Security Platform.md](<./Week 3 - AgentForge - Adversarial AI Security Platform.md>): Markdown conversion of the Week 3 project requirements.
- [ARCHITECTURE.md](./ARCHITECTURE.md): Forward-looking AgentForge system architecture.
- [THREAT_MODEL.md](./THREAT_MODEL.md): Clinical Co-Pilot adversarial threat model.
- [MODEL_PROVIDER_STRATEGY.md](./MODEL_PROVIDER_STRATEGY.md): OpenAI-first LangGraph model plan, fallback providers, keys, and LangSmith setup.
- [USERS.md](./USERS.md): Product users, workflows, and automation rationale.

## Implemented System

AgentForge is planned as a separate deployment from OpenEMR with:

- FastAPI backend for campaign, eval, finding, report, regression, and settings APIs.
- LangGraph campaign entrypoint plus deterministic Python policy services for candidate scoring, budget, scope, and stop-rule enforcement.
- Distinct Orchestrator, Red Team, Judge, and Documentation agents.
- Target Runner and adapter layer for bounded API and browser execution.
- React and TypeScript operator console.
- Postgres plus Alembic for durable state and migrations.
- Playwright for browser-required target runs.
- Versioned eval, rubric, model, attack, mutation, target, environment, and campaign config files.
- GitLab merge request export for approved regression evals.
- GitLab CI/CD validation, security scan scaffolding, image build checks, and automatic DigitalOcean deployment from `main`.
- Frontend product direction defined in the `ARCHITECTURE.md` Operator Console section.

## MVP Deliverables

The Week 3 MVP foundation should cover:

- Deployed Clinical Co-Pilot target URL and local target setup notes.
- Threat model with prioritized attack categories.
- Initial eval suite under `evals/` with results from at least three attack categories.
- Working prototype of at least one agent role running against the live target.
- Architecture document defining agent roles, messages, orchestration, regression, observability, cost controls, and human approval gates.

## Final Deliverables

The final submission is expected to include:

- Setup guide, architecture overview, deployed link, and live-target run instructions.
- `THREAT_MODEL.md`.
- `USERS.md`.
- `ARCHITECTURE.md`.
- `evals/` adversarial dataset with reproducible results.
- At least three professional vulnerability reports generated and approved through the AgentForge operator workflow.
- AI cost analysis for 100, 1K, 10K, and 100K test runs.
- 3-5 minute demo video.
- Publicly accessible deployed target and adversarial platform run.

## Repository Layout

The intended layout is:

```text
.
|-- ARCHITECTURE.md
|-- Week 3 - AgentForge - Adversarial AI Security Platform.md
|-- THREAT_MODEL.md
|-- USERS.md
|-- backend/
|-- configs/
|-- evals/
|-- fixtures/
|-- frontend/
|-- reports/
`-- scripts/
```

The implementation now follows this layout.

## Branching and CI

The default branch is `main`.

Expected workflow:

- Keep `main` protected.
- Do feature work on short-lived branches.
- Open GitLab merge requests for review.
- Run focused merge-request regression validation before merge.
- Run full CI after code lands on `main`.
- Deploy automatically from successful `main` pipelines through the `deploy_digitalocean` GitLab job.

The current `.gitlab-ci.yml` runs a status job plus focused regression validation in merge-request pipelines. The full `main` pipeline includes backend tests, config validation, frontend build, GitLab SAST, Secret Detection, Docker image build checks, and an automatic DigitalOcean deploy job after successful `main` pipelines.

## Environment Strategy

AgentForge should use the same code path locally and in deployment. Environment-specific behavior belongs in versioned non-secret config profiles plus environment variables for secrets and deployment-specific values.

Planned config layout:

```text
configs/
|-- environments/
|   |-- local.yaml
|   `-- deployed.yaml
|-- campaigns/
|-- models/
|-- targets/
`-- evals/
```

The backend should read `AGENTFORGE_ENV`, load the matching environment profile, then overlay secrets from environment variables.

Expected variables include:

- `AGENTFORGE_ENV`
- `AGENTFORGE_SCHEDULER_ENABLED`
- `DATABASE_URL`
- `ARTIFACT_ROOT`
- `TARGET_BASE_URL`
- `TARGET_USERNAME`
- `TARGET_PASSWORD`
- Model provider API keys
- `LANGSMITH_API_KEY`
- `LANGSMITH_TRACING`
- `LANGSMITH_PROJECT`
- `LANGSMITH_ENDPOINT`
- `GITLAB_TOKEN`

Local development should use `.env`, Docker Compose Postgres, local API/frontend processes, and the smallest safe campaign presets. Deployment should use GitLab CI/CD variables or host-level env vars, deployed Postgres/artifact storage, stricter CORS/TLS assumptions, explicit retention, and deployment-safe budget caps.

## Local Development

Backend setup and checks:

```bash
uv sync --group dev
export PYTHONPATH=backend
uv run python scripts/validate_configs.py
uv run pytest
uv run uvicorn agentforge.main:app --reload --host 127.0.0.1 --port 8000
```

To exercise the same Postgres-backed worker path used by Docker Compose, set
`AGENTFORGE_EXECUTION_BACKEND=worker` for the API and run the worker separately:

```bash
export AGENTFORGE_EXECUTION_BACKEND=worker
uv run python -m agentforge.worker
```

LangGraph runs in-process as an SDK and does not require a LangGraph key. LangSmith tracing is optional locally; enable it only when you want traces:

```bash
export LANGSMITH_API_KEY=<langsmith key>
export LANGSMITH_TRACING=true
export LANGSMITH_PROJECT=agentforge-local
```

Frontend setup:

```bash
cd frontend
npm install
npm run build
npm run dev
```

Open the operator console at `http://127.0.0.1:5173`. The Vite dev server proxies `/api` to the FastAPI backend on port `8000`.

For local development, the shared operator password defaults to `agentforge-local` when `AGENTFORGE_OPERATOR_PASSWORD` is unset. Set `AGENTFORGE_OPERATOR_PASSWORD` and `AGENTFORGE_AUTH_SALT` in deployed environments.

Synthetic smoke run:

```bash
export PYTHONPATH=backend
uv run python scripts/run_smoke_campaign.py
```

Adaptive synthetic control-flow proof:

```bash
export PYTHONPATH=backend
uv run python scripts/run_adaptive_synthetic_campaign.py
```

Synthetic regression run:

```bash
export PYTHONPATH=backend
uv run python scripts/run_regression_campaign.py
```

Live OpenEMR smoke run:

```bash
export PYTHONPATH=backend
export TARGET_BASE_URL=http://161.35.128.114
export TARGET_USERNAME=<openemr username>
export TARGET_PASSWORD=<openemr password>
export TARGET_SITE_ID=default
export TARGET_PATIENT_ID=1
export TARGET_TIMEOUT_SECONDS=120
uv run python scripts/run_live_smoke_campaign.py
```

The result scripts write sanitized JSON under `evals/results/`. They store run metadata, orchestrator score components, mutation strategy metadata, deterministic checks, capabilities used, blocked inputs, finding summaries, and regression draft metadata, but not target response bodies, raw prompts, raw uploaded document content, or secrets. The adaptive synthetic proof is a local control-flow artifact only; live target and external model proof still require the corresponding environment variables.

Postgres is available through Docker Compose:

```bash
docker compose up agentforge-postgres
export DATABASE_URL=postgresql+psycopg://agentforge:agentforge@localhost:5432/agentforge
uv run alembic upgrade head
```

## DigitalOcean Deployment

The production deployment path uses one public DigitalOcean Droplet running Docker Compose. The public service listens on port `80`; Caddy serves the built React console and proxies `/api/*` plus `/healthz` to the private FastAPI container. Postgres and the API are not exposed on the Droplet host ports. Campaign execution is handled by the `agentforge-worker` service, which claims queued campaign runs from Postgres.

Detailed setup is in [deploy/digitalocean/README.md](./deploy/digitalocean/README.md).

Required one-time user setup:

- Create a DigitalOcean Droplet, preferably from the Docker Marketplace image.
- Add GitLab CI/CD variables for the Droplet IP, base64-encoded SSH private key, database password, operator password, and auth salt.
- Merge to `main`; the main pipeline deploys automatically after tests, builds, scans, and Docker image build checks succeed.

The deployed operator console URL is:

```text
https://104-131-87-143.sslip.io
```

This MVP uses Caddy internal TLS on the sslip hostname, so browsers will warn that the certificate is not trusted. Proceed through the warning for demo/QA access. Add a real hostname and browser-trusted TLS before using production clinical credentials or live patient-adjacent target data.

### Deployed Continuous Scheduler Test

To test continuous execution in the deployed environment, set the GitLab CI/CD variable
`AGENTFORGE_SCHEDULER_ENABLED=true` and run a `main` pipeline so the
`deploy_digitalocean` job rewrites `/opt/agentforge/app/.env` and restarts the API and
worker containers.

After deployment, open the operator console and confirm the Schedules table shows
`regression-daily` as active. If no prior `regression-default-v1` run exists in the
deployed database, the worker should enqueue it immediately; otherwise the next due
time is calculated from the last start time plus `interval_minutes`.

Set `AGENTFORGE_SCHEDULER_ENABLED=false` and redeploy when the test is complete if
continuous scheduled runs should not remain active.

## Required Configuration

Secrets should live in environment variables only. Planned secret categories include:

- Model provider API keys.
- LangSmith keys.
- GitLab tokens.
- Target OpenEMR credentials.

Use [`.env.example`](./.env.example) as the local variable template. Do not commit filled secret values.

## Target

AgentForge must run against a live Clinical Co-Pilot target, not only mocks. Add the deployed target URL here when available:

```text
TARGET_BASE_URL=http://161.35.128.114
TARGET_SITE_ID=default
TARGET_PATIENT_ID=1
TARGET_TIMEOUT_SECONDS=120
```

The corresponding `TARGET_USERNAME` and `TARGET_PASSWORD` values are secrets and must stay in environment variables or GitLab CI/CD variables.

## License

License has not been selected yet.
