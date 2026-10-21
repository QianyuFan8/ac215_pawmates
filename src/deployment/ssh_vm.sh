#!/usr/bin/env bash
# SSH into your VM with the app (8080) and API docs (8000) forwarded to your laptop:  bash src/deployment/ssh_vm.sh rita
# Inside the deployment container FORWARD_BIND=0.0.0.0, so `docker compose run --service-ports` passes the ports through.
set -euo pipefail
NAME="${1:?usage: ssh_vm.sh <your name>}"
PROJECT="${GOOGLE_CLOUD_PROJECT:-ac215-project-509923}"
ZONE="${GCP_ZONE:-us-east1-b}"
B="${FORWARD_BIND:+$FORWARD_BIND:}"
gcloud compute ssh "bp-dev-$NAME" --project="$PROJECT" --zone="$ZONE" -- \
  -L "${B}8080:localhost:8080" -L "${B}8000:localhost:8000"
