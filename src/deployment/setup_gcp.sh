#!/usr/bin/env bash
# One-time Google Cloud setup for the Cloud Run DEPLOYMENT (milestone 4+). Dev VMs: src/deployment/setup_team.sh.
#   export PROJECT_ID=my-project REGION=us-east1 GITHUB_REPO=org/betterpaws
#   bash src/deployment/setup_gcp.sh
# Afterwards every push to main is deployed by .github/workflows/deploy.yml.
set -euo pipefail

: "${PROJECT_ID:?set PROJECT_ID}"
: "${GITHUB_REPO:?set GITHUB_REPO as owner/repo}"
REGION="${REGION:-us-east1}"
AR_REPO=betterpaws
SQL_INSTANCE=betterpaws-pg
DB_NAME=betterpaws
DB_USER=betterpaws
BUCKET="${PROJECT_ID}-betterpaws"   # shared with the dev VMs: audio/ reports/ kb/ snapshots/
PROJECT_NUMBER=$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')

gcloud config set project "$PROJECT_ID"

echo "== APIs"
gcloud services enable run.googleapis.com artifactregistry.googleapis.com sqladmin.googleapis.com \
  secretmanager.googleapis.com speech.googleapis.com storage.googleapis.com iamcredentials.googleapis.com \
  sts.googleapis.com cloudbuild.googleapis.com

echo "== Artifact Registry"
gcloud artifacts repositories create "$AR_REPO" --repository-format=docker --location="$REGION" \
  --description="BetterPaws images" || true

echo "== Cloud Storage (one private, versioned bucket)"
gcloud storage buckets create "gs://$BUCKET" --location="$REGION" --uniform-bucket-level-access \
  --public-access-prevention || true
gcloud storage buckets update "gs://$BUCKET" --versioning

echo "== Cloud SQL (PostgreSQL 16, smallest shared-core tier; PG16 defaults to Enterprise Plus, so set ENTERPRISE)"
gcloud sql instances create "$SQL_INSTANCE" --database-version=POSTGRES_16 --edition=ENTERPRISE \
  --tier=db-f1-micro --region="$REGION" --storage-size=10 --storage-auto-increase || true
gcloud sql databases create "$DB_NAME" --instance="$SQL_INSTANCE" || true
DB_PASS=$(openssl rand -base64 24 | tr -d '/+=')
gcloud sql users create "$DB_USER" --instance="$SQL_INSTANCE" --password="$DB_PASS" || \
  gcloud sql users set-password "$DB_USER" --instance="$SQL_INSTANCE" --password="$DB_PASS"
CONN="${PROJECT_ID}:${REGION}:${SQL_INSTANCE}"
# psycopg connects through the Cloud SQL unix socket that Cloud Run mounts at /cloudsql/<conn>
DB_URL="postgresql://${DB_USER}:${DB_PASS}@/${DB_NAME}?host=/cloudsql/${CONN}"

echo "== Secrets"
printf '%s' "$DB_URL" | gcloud secrets create betterpaws-db-url --data-file=- || \
  printf '%s' "$DB_URL" | gcloud secrets versions add betterpaws-db-url --data-file=-
gcloud secrets describe betterpaws-llm-key >/dev/null 2>&1 || \
  printf '%s' "${LLM_API_KEY:-none}" | gcloud secrets create betterpaws-llm-key --data-file=-

echo "== Runtime service accounts (least privilege, one per service)"
for SA in bp-api bp-rag bp-chroma bp-frontend bp-deployer; do
  gcloud iam service-accounts create "$SA" --display-name="BetterPaws $SA" || true
done
sa() { echo "$1@${PROJECT_ID}.iam.gserviceaccount.com"; }

# api: Cloud SQL, its two buckets, Speech-to-Text, secrets
gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$(sa bp-api)" --role=roles/cloudsql.client --condition=None
gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$(sa bp-api)" --role=roles/speech.client --condition=None
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$(sa bp-api)" --role=roles/storage.objectAdmin
for S in betterpaws-db-url betterpaws-llm-key; do
  gcloud secrets add-iam-policy-binding "$S" --member="serviceAccount:$(sa bp-api)" --role=roles/secretmanager.secretAccessor
done
gcloud secrets add-iam-policy-binding betterpaws-llm-key --member="serviceAccount:$(sa bp-rag)" --role=roles/secretmanager.secretAccessor
# (run.invoker api->rag and rag->chromadb are granted per service in the workflow after the services exist)

echo "== Deployer SA for GitHub Actions"
for R in roles/run.admin roles/artifactregistry.writer roles/iam.serviceAccountUser; do
  gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$(sa bp-deployer)" --role="$R" --condition=None
done

echo "== Workload Identity Federation (keyless GitHub -> GCP)"
gcloud iam workload-identity-pools create github --location=global --display-name="GitHub" || true
gcloud iam workload-identity-pools providers create-oidc github-oidc --location=global --workload-identity-pool=github \
  --issuer-uri="https://token.actions.githubusercontent.com" \
  --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository" \
  --attribute-condition="assertion.repository=='${GITHUB_REPO}'" || true
gcloud iam service-accounts add-iam-policy-binding "$(sa bp-deployer)" --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/github/attribute.repository/${GITHUB_REPO}"

cat <<EOF

Done. Add these GitHub repository variables (Settings > Secrets and variables > Actions > Variables):
  GCP_PROJECT_ID      = ${PROJECT_ID}
  GCP_REGION          = ${REGION}
  GCP_WIF_PROVIDER    = projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/github/providers/github-oidc
  GCP_DEPLOYER_SA     = $(sa bp-deployer)
  CLOUDSQL_CONNECTION = ${CONN}
  GCS_BUCKET          = ${BUCKET}
Set the real LLM key later with:  printf '%s' 'sk-...' | gcloud secrets versions add betterpaws-llm-key --data-file=-
EOF
