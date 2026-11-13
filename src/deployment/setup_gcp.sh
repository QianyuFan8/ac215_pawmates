#!/usr/bin/env bash
# One-time Google Cloud setup for the Cloud Run deployment. Run ONCE by a project owner (DEPLOY.md step 2):
#
#     bash src/deployment/setup_gcp.sh                      # project ac215-project-509923, region us-central1
#     PROJECT_ID=... REGION=... bash src/deployment/setup_gcp.sh
#
# Safe to run again: everything that exists is kept (the database password is NOT reset).
# Creates what deploy_cloudrun.sh needs, the same pieces as the course tutorial (APIs, runtime identities
# with only the roles they use, no keys) plus a database:
#   APIs | Artifact Registry repo `betterpaws` | bucket <project>-betterpaws | Cloud SQL Postgres `betterpaws-pg`
#   secrets `betterpaws-db-url`, `betterpaws-session-key` | runtime service accounts bp-api, bp-rag, bp-chroma, bp-frontend
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-ac215-project-509923}"
REGION="${REGION:-us-central1}"
AR_REPO=betterpaws
BUCKET="${PROJECT_ID}-betterpaws"   # shared with the dev VMs: audio/ reports/ kb/
SQL_INSTANCE=betterpaws-pg
DB_NAME=betterpaws
DB_USER=betterpaws
SECRET=betterpaws-db-url
SESSION_SECRET=betterpaws-session-key   # signs the sign-in session cookie (app/auth.py)
G="gcloud --project=$PROJECT_ID --quiet"
sa() { echo "$1@${PROJECT_ID}.iam.gserviceaccount.com"; }
role() { $G projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$(sa "$1")" --role="$2" \
           --condition=None >/dev/null && echo "   $1: $2"; }

echo "== 1/6 APIs (a few minutes the first time)"
$G services enable run.googleapis.com artifactregistry.googleapis.com sqladmin.googleapis.com \
  secretmanager.googleapis.com speech.googleapis.com storage.googleapis.com aiplatform.googleapis.com \
  iam.googleapis.com logging.googleapis.com monitoring.googleapis.com

echo "== 2/6 Artifact Registry repository for our images: ${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}"
$G artifacts repositories describe "$AR_REPO" --location="$REGION" >/dev/null 2>&1 \
  && echo "   exists" \
  || $G artifacts repositories create "$AR_REPO" --repository-format=docker --location="$REGION" --description="BetterPaws images"

echo "== 3/6 Cloud Storage bucket gs://$BUCKET (private)"
$G storage buckets describe "gs://$BUCKET" >/dev/null 2>&1 \
  && echo "   exists" \
  || $G storage buckets create "gs://$BUCKET" --location="$REGION" --uniform-bucket-level-access --public-access-prevention

echo "== 4/6 Cloud SQL: PostgreSQL 16, smallest shared-core tier (creating it takes ~10 minutes)"
if $G sql instances describe "$SQL_INSTANCE" >/dev/null 2>&1; then
  echo "   instance exists"
else
  # PG16 defaults to the Enterprise Plus edition, which has no shared-core tier: ask for ENTERPRISE
  $G sql instances create "$SQL_INSTANCE" --database-version=POSTGRES_16 --edition=ENTERPRISE \
    --tier=db-f1-micro --region="$REGION" --storage-size=10 --storage-auto-increase
fi
$G sql databases describe "$DB_NAME" --instance="$SQL_INSTANCE" >/dev/null 2>&1 \
  || $G sql databases create "$DB_NAME" --instance="$SQL_INSTANCE"

echo "== 5/6 Database password and session key -> Secret Manager (neither is ever printed)"
if $G secrets describe "$SECRET" >/dev/null 2>&1; then
  echo "   secret $SECRET exists: keeping the current password"
else
  DB_PASS=$(openssl rand -base64 24 | tr -d '/+=')
  $G sql users create "$DB_USER" --instance="$SQL_INSTANCE" --password="$DB_PASS" >/dev/null 2>&1 \
    || $G sql users set-password "$DB_USER" --instance="$SQL_INSTANCE" --password="$DB_PASS" >/dev/null
  CONN="${PROJECT_ID}:${REGION}:${SQL_INSTANCE}"
  # Cloud Run mounts the Cloud SQL unix socket at /cloudsql/<connection name>; psycopg connects through it
  printf '%s' "postgresql://${DB_USER}:${DB_PASS}@/${DB_NAME}?host=/cloudsql/${CONN}" \
    | $G secrets create "$SECRET" --data-file=- >/dev/null
  unset DB_PASS
  echo "   created secret $SECRET"
fi
if $G secrets describe "$SESSION_SECRET" >/dev/null 2>&1; then
  echo "   secret $SESSION_SECRET exists: keeping it (replacing it signs everyone out)"
else
  openssl rand -base64 48 | tr -d '\n' | $G secrets create "$SESSION_SECRET" --data-file=- >/dev/null
  echo "   created secret $SESSION_SECRET"
fi

echo "== 6/6 Runtime identities: one service account per Cloud Run service, only the roles it uses"
for A in bp-api bp-rag bp-chroma bp-frontend; do
  $G iam service-accounts describe "$(sa $A)" >/dev/null 2>&1 \
    || $G iam service-accounts create "$A" --display-name="BetterPaws $A runtime"
done
# api: database, audio/report files, Speech-to-Text, Gemini, its DB secret
role bp-api roles/cloudsql.client
role bp-api roles/speech.client
role bp-api roles/aiplatform.user
role bp-api roles/serviceusage.serviceUsageConsumer
$G storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$(sa bp-api)" \
  --role=roles/storage.objectAdmin >/dev/null && echo "   bp-api: storage.objectAdmin on gs://$BUCKET"
$G secrets add-iam-policy-binding "$SECRET" --member="serviceAccount:$(sa bp-api)" \
  --role=roles/secretmanager.secretAccessor >/dev/null && echo "   bp-api: secretAccessor on $SECRET"
$G secrets add-iam-policy-binding "$SESSION_SECRET" --member="serviceAccount:$(sa bp-api)" \
  --role=roles/secretmanager.secretAccessor >/dev/null && echo "   bp-api: secretAccessor on $SESSION_SECRET"
# rag: Gemini for the cited answers (also runs the knowledge-base load job)
role bp-rag roles/aiplatform.user
role bp-rag roles/serviceusage.serviceUsageConsumer
# bp-chroma and bp-frontend call no Google API: no roles.
# Who may CALL a private service (api -> rag, rag -> chromadb) is granted by deploy_cloudrun.sh once they exist.

cat <<EOF

Done. Next (DEPLOY.md step 3), from the repository root on the VM:
  bash src/deployment/deploy_cloudrun.sh first     # everything + database tables and the demo case
EOF
