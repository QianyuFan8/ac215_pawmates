# Environment setup (team of 3, Google Cloud project `ac215-project`)

Each teammate gets **their own Compute Engine VM** that runs the full Docker stack. The team **shares** one
Cloud Storage bucket, one Artifact Registry repo and the Speech-to-Text API. Nobody needs a JSON key: the VMs
run as the service account `bp-vm`, and the containers inherit its permissions from the VM.

| Shared (created once by the owner) | Per person |
|---|---|
| bucket `gs://ac215-project-betterpaws` (audio/, reports/, kb/, snapshots/) | VM `bp-dev-<name>` (e2-standard-4, Ubuntu 24.04, 50 GB) |
| Artifact Registry `us-east1-docker.pkg.dev/ac215-project/betterpaws` | git clone + `.env` on that VM |
| service account `bp-vm` (Storage on the bucket, Speech-to-Text, registry read) | |

## 0. Tools on your laptop (everyone)

Only **Docker Desktop** (or Docker Engine with Compose v2) and **Git** are required. The Google Cloud CLI
comes in the `deployment` container:

```bash
git clone <team repo> && cd betterpaws
docker compose run --rm --service-ports deployment     # opens a shell with gcloud + ssh, repo at /app
gcloud auth login                                      # inside the container; the login is saved in ~/.config/gcloud on your laptop
gcloud config set project ac215-project
```

Run the `bash src/deployment/...` and `gcloud` commands below **inside that shell**. (Already have the Google
Cloud CLI on your laptop? Run them there; they are the same.)

## 1. Owner, once (whoever owns `ac215-project`)

```bash
git clone <team repo> && cd betterpaws
bash src/deployment/setup_team.sh                     # APIs, bucket, Artifact Registry, bp-vm service account
bash src/deployment/add_member.sh <teammate-2 email>  # compute instance admin, SA user, registry writer, bucket objects, viewer
bash src/deployment/add_member.sh <teammate-3 email>
```

## 2. Every teammate: create and enter your VM

```bash
bash src/deployment/create_vm.sh rita   # use your own name: bp-dev-rita / bp-dev-lavinia / bp-dev-iris
bash src/deployment/ssh_vm.sh rita      # ssh + forwards ports 8080 (app) and 8000 (API docs) to your laptop
```

The startup script installs Docker and git at first boot (about 2 minutes). On your **first** login,
let your user run Docker without sudo, then log out and back in:

```bash
sudo usermod -aG docker $USER && exit
bash src/deployment/ssh_vm.sh rita
docker run --rm hello-world   # sanity check
```

## 3. On the VM: get the code and run the pipeline

```bash
git clone <team repo> && cd betterpaws
cp .env.example .env          # offline defaults
sed -i 's/^STORAGE_BACKEND=.*/STORAGE_BACKEND=gcs/; s/^STT_BACKEND=.*/STT_BACKEND=google/' .env   # use the shared bucket + Speech-to-Text
docker compose up             # ONE command: builds the images, runs the 6 pipeline jobs in order, keeps the app up
```

Logs stream in the terminal; the pipeline is done when `case-ingest` and `retrieval-eval` have exited with code 0.
Open http://localhost:8080 on your laptop (the ssh tunnel forwards it). Outputs and per-job logs land in `artifacts/`.
For screenshots, run it in the background instead: `docker compose up -d`, then `docker compose ps -a`.
Without GCP (e.g. on a laptop), the same `docker compose up` with no `.env` runs fully offline.

## 4. Daily use and cost control

| Task | Command |
|---|---|
| see all team VMs (milestone screenshot) | `gcloud compute instances list --filter=labels.team=betterpaws` or Console > Compute Engine > VM instances |
| images + containers on your VM (milestone screenshots) | `docker images` · `docker compose ps -a` |
| stop paying when you are done for the day | `gcloud compute instances stop bp-dev-rita --zone us-east1-b` (start again: `... start ...`) |
| wipe local DB/vectors and rerun from zero | `docker compose down -v && docker compose up` |
| laptop with your own GCP login instead of a VM | `gcloud auth application-default login`, then `docker compose -f docker-compose.yml -f docker-compose.laptop.yml up` |

VS Code: install "Remote - SSH", run `gcloud compute config-ssh` once, then connect to `bp-dev-<name>.us-east1-b.ac215-project`.

## 5. Sharing containers within the team

* **Source of truth = the GitHub repo.** Every Dockerfile + `pyproject.toml` + `uv.lock` is in git, so
  `docker compose up` on any VM rebuilds identical images. This is how teammates normally get the containers.
* **Prebuilt images = Artifact Registry** (private to the project, no Docker Hub needed). GitHub Actions builds
  `linux/amd64` images tagged with the git commit and pushes them on every push to `main`. Pull with
  `gcloud auth configure-docker us-east1-docker.pkg.dev` then `docker pull <registry>/api:<sha>`.
* Apple-silicon Macs: images built locally are arm64 and won't run on the VMs or Cloud Run; let CI push images,
  or build with `docker buildx build --platform linux/amd64 ...`.
* Secrets (`.env`, LLM keys) are never committed; share them through Secret Manager or a password manager.
