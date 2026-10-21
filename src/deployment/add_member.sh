#!/usr/bin/env bash
# Give a teammate access to the project (owner runs it):  bash src/deployment/add_member.sh lavinia@g.harvard.edu
set -euo pipefail
EMAIL="${1:?usage: add_member.sh <teammate email>}"
PROJECT="${GOOGLE_CLOUD_PROJECT:-ac215-project-509923}"
for R in roles/compute.instanceAdmin.v1 roles/iam.serviceAccountUser roles/artifactregistry.writer \
         roles/storage.objectAdmin roles/viewer; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member="user:$EMAIL" --role="$R" --condition=None >/dev/null
done
echo "added $EMAIL to $PROJECT"
