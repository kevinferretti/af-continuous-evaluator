# DigitalOcean Deployment

This deployment path runs AgentForge on one public DigitalOcean Droplet with Docker Compose:

- Caddy serves the built React operator console on port 80.
- Caddy proxies `/api/*` and `/healthz` to the private FastAPI container.
- Postgres and the API are reachable only on the Docker network.
- GitLab CI validates the source, copies it to the Droplet, then builds and deploys images on the Droplet over SSH.

## One-Time DigitalOcean Setup

1. Create a DigitalOcean Droplet. The Docker Marketplace image is the quickest path because it already includes Docker Engine and Docker Compose.
2. Add your SSH key when creating the Droplet.
3. Use a DigitalOcean Cloud Firewall or `ufw` to allow:
   - SSH, ideally from your IP only.
   - TCP 80 from the public internet.
4. Bootstrap the Droplet:

```bash
scp deploy/digitalocean/bootstrap-droplet.sh root@DROPLET_IP:/root/bootstrap-droplet.sh
ssh root@DROPLET_IP "bash /root/bootstrap-droplet.sh"
```

The app URL will be:

```text
http://DROPLET_IP
```

## GitLab CI/CD Variables

Create these variables in GitLab under **Settings > CI/CD > Variables**. Mark secrets as masked and protected if deploying only from protected branches.

Required:

```text
DIGITALOCEAN_HOST=DROPLET_IP
DIGITALOCEAN_SSH_PRIVATE_KEY_B64=<base64 private key that can SSH to root@DROPLET_IP>
POSTGRES_PASSWORD=<random database password>
AGENTFORGE_OPERATOR_PASSWORD=<operator login password>
AGENTFORGE_AUTH_SALT=<random signing salt>
```

Optional, depending on which integrations are live:

```text
TARGET_BASE_URL=http://161.35.128.114
TARGET_USERNAME=<OpenEMR username>
TARGET_PASSWORD=<OpenEMR password>
TARGET_SITE_ID=default
TARGET_PATIENT_ID=1
TARGET_TIMEOUT_SECONDS=120
OPENAI_API_KEY=
ANTHROPIC_API_KEY=
MISTRAL_API_KEY=
COHERE_API_KEY=
TOGETHER_API_KEY=
FIREWORKS_API_KEY=
GROQ_API_KEY=
CEREBRAS_API_KEY=
OPENROUTER_API_KEY=
OLLAMA_BASE_URL=
LANGSMITH_API_KEY=
LANGSMITH_TRACING=true
LANGSMITH_PROJECT=agentforge-deployed
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
GITLAB_TOKEN=
GITLAB_PROJECT_PATH=kevinferretti/af-continuous-evaluator
GITLAB_DEFAULT_BRANCH=main
```

Use values without spaces or shell metacharacters for the required passwords/salts because the deploy job writes a Docker Compose `.env` file on the Droplet.
Keep `TARGET_USERNAME` and `TARGET_PASSWORD` masked. The target URL, site id, patient id, and timeout are non-secret deployment settings for the current IP-only MVP.

LangGraph itself is an SDK dependency and does not require a hosted LangGraph key for this deployment. LangSmith is separate observability; set `LANGSMITH_API_KEY` plus `LANGSMITH_TRACING=true` if you want campaign traces in LangSmith. Only add non-OpenAI provider keys when testing the fallback profiles documented in `MODEL_PROVIDER_STRATEGY.md`.

On Windows, generate `DIGITALOCEAN_SSH_PRIVATE_KEY_B64` from the private key that matches the Droplet SSH public key:

```powershell
[Convert]::ToBase64String([IO.File]::ReadAllBytes("$HOME\.ssh\id_ed25519"))
```

## Deploy

1. Merge the deployment branch into `main`.
2. Wait for the `main` pipeline to test, build, scan, and run image build checks:
   - `agentforge-api`
   - `agentforge-web`
3. The `deploy_digitalocean` job runs automatically after tests, builds, scans, and image build checks succeed.
4. Check:

```bash
curl http://DROPLET_IP/healthz
```

Then open the deployed HTTPS hostname and log in with `AGENTFORGE_OPERATOR_PASSWORD`. The raw Droplet IP remains available over HTTP for direct health checks.

The currently deployed AgentForge MVP is available at:

```text
https://104-131-87-143.sslip.io
```

The sslip hostname uses Caddy internal TLS. Browsers will show an untrusted-certificate warning; proceed through it for demo/QA access. Health can be checked through HTTPS with certificate validation disabled:

```bash
curl -k https://104-131-87-143.sslip.io/healthz
```

The raw Droplet IP remains available over HTTP for direct health checks:

```text
http://104.131.87.143
```

The current public OpenEMR Clinical Co-Pilot target used by live smoke runs is:

```text
http://161.35.128.114
```

## Notes

This MVP uses an untrusted Caddy internal certificate because the temporary sslip hostname is not intended to be the production identity. Do not use production clinical credentials over this endpoint. When a real domain or subdomain is available, put Caddy behind that hostname and enable browser-trusted HTTPS before running live target evaluations.
