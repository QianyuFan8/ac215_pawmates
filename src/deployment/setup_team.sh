#!/usr/bin/env bash
# Team-level Google Cloud setup for the dev VMs (project owner runs once):  bash src/deployment/setup_team.sh
#   - APIs, one shared bucket (audio/ reports/ kb/ snapshots/), Artifact Registry repo,
#   - service account `bp-vm` that every team VM runs as (no JSON keys anywhere).
set -euo pipefail
PROJECT="${1:-ac215-project-509923}"; REGION="${2:-us-east1}"; BUCKET="${3:-${PROJECT}-betterpaws}"
gcloud config set project "$PROJECT"

gcloud services enable compute.googleapis.com storage.googleapis.com speech.googleapis.com aiplatform.googleapis.com \
  artifactregistry.googleapis.com iam.googleapis.com

# one bucket, private, versioned (raw audio is evidence; old generations are kept)
gcloud storage buckets create "gs://$BUCKET" --location="$REGION" --uniform-bucket-level-access \
  --public-access-prevention 2>/dev/null || echo "bucket gs://$BUCKET exists"
gcloud storage buckets update "gs://$BUCKET" --versioning

gcloud artifacts repositories create betterpaws --repository-format=docker --location="$REGION" \
  --description="BetterPaws images" 2>/dev/null || echo "Artifact Registry repo exists"

SA="bp-vm@${PROJECT}.iam.gserviceaccount.com"
gcloud iam service-accounts create bp-vm --display-name="BetterPaws dev VMs" 2>/dev/null || echo "SA exists"
for R in roles/speech.client roles/aiplatform.user roles/artifactregistry.reader roles/logging.logWriter; do   # aiplatform.user: Gemini on Vertex AI (LLM_API_KEY=adc)
  gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$SA" --role="$R" --condition=None >/dev/null
done
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$SA" --role=roles/storage.objectAdmin >/dev/null

echo "Done. Bucket gs://$BUCKET, registry ${REGION}-docker.pkg.dev/${PROJECT}/betterpaws, VM SA $SA"
echo "Next: bash src/deployment/add_member.sh <teammate email>   then each person: bash src/deployment/create_vm.sh <name>"
