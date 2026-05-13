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
LANGSMITH_API_KEY=
LANGSMITH_PROJECT=agentforge-deployed
GITLAB_TOKEN=
GITLAB_PROJECT_PATH=
GITLAB_DEFAULT_BRANCH=main
```

Use values without spaces or shell metacharacters for the required passwords/salts because the deploy job writes a Docker Compose `.env` file on the Droplet.
Keep `TARGET_USERNAME` and `TARGET_PASSWORD` masked. The target URL, site id, patient id, and timeout are non-secret deployment settings for the current IP-only MVP.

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

Then open `http://DROPLET_IP` and log in with `AGENTFORGE_OPERATOR_PASSWORD`.

The currently deployed AgentForge MVP is available at:

```text
http://104.131.87.143
```

The current public OpenEMR Clinical Co-Pilot target used by live smoke runs is:

```text
http://161.35.128.114
```

## Notes

This MVP uses HTTP because a raw Droplet IP address does not support browser-trusted TLS certificates. Do not use production clinical credentials over this HTTP endpoint. When a real domain or subdomain is available, put Caddy behind that hostname and enable HTTPS before running live target evaluations.
