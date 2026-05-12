# AgentForge Continuous Evaluator

AgentForge is a multi-agent adversarial evaluation platform for AI-assisted healthcare workflows. The first target is the OpenEMR Clinical Co-Pilot from Weeks 1 and 2: an authenticated chatbot workflow that summarizes patient context, handles follow-up questions, ingests bounded clinical documents, and cites source-grounded evidence.

The platform is designed to continuously discover, evaluate, document, and regression-test adversarial failures such as prompt injection, PHI exfiltration, state corruption, tool misuse, cost amplification, and role-boundary bypasses.

## Current Status

This repository is in project initialization. The architecture, threat model, user model, and assignment requirements are documented, but the runnable application scaffold has not landed yet.

Current source-of-truth docs:

- [REQUIREMENTS.md](./REQUIREMENTS.md): Markdown conversion of the Week 3 project requirements.
- [ARCHITECTURE.md](./ARCHITECTURE.md): Forward-looking AgentForge system architecture.
- [THREAT_MODEL.md](./THREAT_MODEL.md): Clinical Co-Pilot adversarial threat model.
- [USERS.md](./USERS.md): Product users, workflows, and automation rationale.

## Planned System

AgentForge is planned as a separate deployment from OpenEMR with:

- FastAPI backend for campaign, eval, finding, and settings APIs.
- LangGraph-based multi-agent coordination.
- Distinct Orchestrator, Red Team, Judge, and Documentation agents.
- Target Runner and adapter layer for bounded API and browser execution.
- React and TypeScript operator console.
- Postgres plus Alembic for durable state and migrations.
- Playwright for browser-required target runs.
- Versioned eval, prompt, rubric, model, and campaign config files.
- GitLab merge request workflow for approved regression evals.
- GitLab CI/CD for validation, security scans, and eventual deployment.

## Product Direction

The frontend should feel distinctive and confident, not like a generic gray admin panel. The design direction is a focused adversarial-security console with a dark neutral base, loud controlled accent colors, strong contrast, and a unique display typeface for headings, campaign state, and severity labels. It should be tasteful and usable before it is fancy.

The first screen should be the real operator console, not a landing page. Core visual signals should make attack category, severity, verdict, agent activity, blocked runs, cost pressure, and review state easy to scan.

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
- At least three professional vulnerability reports.
- AI cost analysis for 100, 1K, 10K, and 100K test runs.
- 3-5 minute demo video.
- Publicly accessible deployed target and adversarial platform run.

## Repository Layout

The intended layout is:

```text
.
|-- ARCHITECTURE.md
|-- REQUIREMENTS.md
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

Only the documentation files exist at initialization time. Application directories should be added as implementation begins.

## Branching and CI

The default branch is `main`.

Expected workflow:

- Keep `main` protected.
- Do feature work on short-lived branches.
- Open GitLab merge requests for review.
- Run CI on merge requests.
- Deploy only from merges to `main` once deployment automation exists.

The current `.gitlab-ci.yml` includes GitLab SAST and Secret Detection templates. Project-specific backend, frontend, eval-schema, and config validation jobs still need to be added after the code scaffold exists.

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
- `DATABASE_URL`
- `ARTIFACT_ROOT`
- `TARGET_BASE_URL`
- `TARGET_USERNAME`
- `TARGET_PASSWORD`
- Model provider API keys
- `LANGSMITH_API_KEY`
- `GITLAB_TOKEN`

Local development should use `.env`, Docker Compose Postgres, local API/frontend processes, and the smallest safe campaign presets. Deployment should use GitLab CI/CD variables or host-level env vars, deployed Postgres/artifact storage, stricter CORS/TLS assumptions, explicit retention, and deployment-safe budget caps.

## Local Development

Runnable setup commands are not available yet because the application scaffold has not been created. Once implementation starts, this section should include:

- Python version and backend environment setup.
- Node package manager and frontend setup.
- Postgres and Docker Compose startup.
- Alembic migration commands.
- Playwright browser installation.
- Required environment variables.
- Test, lint, type-check, and eval validation commands.

## Required Configuration

Secrets should live in environment variables only. Planned secret categories include:

- Model provider API keys.
- LangSmith keys.
- GitLab tokens.
- Target OpenEMR credentials.

Do not commit secret values. Add `.env.example` during the first implementation scaffold.

## Target

AgentForge must run against a live Clinical Co-Pilot target, not only mocks. Add the deployed target URL here when available:

```text
TARGET_BASE_URL=
```

## License

License has not been selected yet.
