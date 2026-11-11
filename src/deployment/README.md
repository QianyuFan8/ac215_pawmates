# deployment

Infrastructure for Google Cloud (project `ac215-project-509923`), packaged as a container so nobody has to install
the Google Cloud CLI: the image has a pinned `google-cloud-cli` and ssh; the steps are short bash scripts.
It is a tool, not part of the pipeline, so `docker compose up` does not start it (compose profile `deploy`).

```bash
docker compose run --rm --service-ports deployment
# inside the container (the repo is mounted at /app, your gcloud login is kept in ~/.config/gcloud on the laptop)
gcloud auth login && gcloud config set project ac215-project-509923
bash src/deployment/create_vm.sh rita   # then: bash src/deployment/ssh_vm.sh rita
```

`--service-ports` publishes 8080 and 8000, so the ssh tunnel opened by `ssh_vm.sh` inside the container
reaches http://localhost:8080 on the laptop. Do not run the local stack at the same time (same ports).

| Script | Run by | What it does |
|---|---|---|
| `setup_team.sh` | project owner, once | enables APIs, creates the shared bucket, Artifact Registry repo and the `bp-vm` service account |
| `add_member.sh <email>` | project owner, per teammate | compute admin, SA user, registry writer, bucket objects, viewer |
| `create_vm.sh <name>` | each teammate | VM `bp-dev-<name>`: e2-standard-4, Ubuntu 24.04, 50 GB, runs as `bp-vm` |
| `ssh_vm.sh <name>` | each teammate | ssh with ports 8080 + 8000 forwarded to the laptop |
| `vm_startup.sh` | every dev VM at boot (passed by `create_vm.sh`) | installs Docker, git |
| `setup_gcp.sh` | project owner, once | Cloud Run prerequisites: APIs, registry, bucket, Cloud SQL, DB secret, one runtime service account per service |
| `deploy_cloudrun.sh <step>` | owner, on the VM | build + push images, deploy the 4 Cloud Run services and 2 jobs, smoke test, cleanup ([DEPLOY.md](../../DEPLOY.md)) |
| `setup_monitoring.py` | owner, once after the first deploy | log-based metrics, uptime checks, alert policies, dashboard ([DEPLOY.md](../../DEPLOY.md#monitoring)) |

No service-account JSON keys are created anywhere: VMs run as `bp-vm`, each Cloud Run service runs as its own `bp-*` account.

```bash
docker build -f src/deployment/Dockerfile -t betterpaws-deployment .   # from the repo root
cd src/deployment && uv run pytest     # scripts parse, fail fast, need their argument, never create keys
```

Step-by-step instructions: [SETUP.md](../../SETUP.md).
