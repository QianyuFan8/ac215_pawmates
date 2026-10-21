#!/usr/bin/env bash
# Create your own dev VM (Ubuntu 24.04; Docker + git installed at first boot):  bash src/deployment/create_vm.sh rita
set -euo pipefail
NAME="${1:?usage: create_vm.sh <your name>}"
PROJECT="${GOOGLE_CLOUD_PROJECT:-ac215-project-509923}"
ZONE="${GCP_ZONE:-us-east1-b}"
HERE="$(cd "$(dirname "$0")" && pwd)"
gcloud compute instances create "bp-dev-$NAME" --project="$PROJECT" --zone="$ZONE" \
  --machine-type=e2-standard-4 --image-family=ubuntu-2404-lts-amd64 --image-project=ubuntu-os-cloud \
  --boot-disk-size=50GB --labels="team=betterpaws,owner=$NAME" \
  --service-account="bp-vm@$PROJECT.iam.gserviceaccount.com" --scopes=cloud-platform \
  --metadata-from-file=startup-script="$HERE/vm_startup.sh"
