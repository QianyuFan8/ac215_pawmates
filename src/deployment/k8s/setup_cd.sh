#!/usr/bin/env bash
# One-time setup for continuous deployment from GitHub Actions to GKE, with no JSON key (DEPLOY_K8S.md
# "Continuous deployment"). Run once as a project owner, inside the deployment container, after k8s.sh setup:
#
#     bash src/deployment/k8s/setup_cd.sh
#
# What it creates (safe to re-run):
#   * Workload Identity Federation pool `github` with OIDC provider `github-actions`, which trusts GitHub's token
#     issuer ONLY for this repository (by its numeric id, so a renamed or re-created repo cannot reuse it) and
#     ONLY for the main branch.
#   * Service account bp-deployer, which that identity may impersonate. Each run gets a token that lasts an hour.
#   * The roles bp-deployer needs, each on the narrowest resource that works:
#       Artifact Registry repo betterpaws  artifactregistry.writer          push the images
#       Pulumi state bucket                storage.objectAdmin              read and write the stack state
#       KMS key pulumi/state               cloudkms.cryptoKeyEncrypterDecrypter  the secrets in the state
#       secrets betterpaws-db-url, -session-key  secretmanager.secretAccessor + secretmanager.viewer
#                                          read the latest version (Pulumi looks up its metadata, then its value)
#                                          and copy it into the Kubernetes Secret
#       project                            container.developer              Kubernetes objects in the cluster
#       project                            serviceusage.serviceUsageConsumer  call the APIs as this project
#       models bucket <project>-models     storage.objectAdmin              store retrained versions, approved.json
#   * The models bucket itself (versioned, private), readable by bp-rag only (storage.objectViewer).
#     Not granted on purpose: changing the cluster itself, the static IP or the Workload Identity bindings of
#     bp-api and bp-rag. Those rarely change; when they do, a project owner runs k8s.sh up by hand.
set -Eeuo pipefail

PROJECT_ID="${PROJECT_ID:-ac215-project-509923}"
REGION="${REGION:-us-central1}"
REPO="${REPO:-QianyuFan8/ac215_pawmates}"
POOL=github
PROVIDER=github-actions
SA_NAME=bp-deployer
SA="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
G="gcloud --project=$PROJECT_ID --quiet"
say() { printf '\n== %s\n' "$*"; }
trap 'say "FAILED at line $LINENO: $BASH_COMMAND"' ERR

PROJECT_NUMBER=$($G projects describe "$PROJECT_ID" --format='value(projectNumber)')
# GitHub's numeric repository id: stays the same if the repo is renamed, and is not reused by a new repo with the old name.
# A private repo answers 404 to an anonymous request, so ask the signed-in gh first (or pass REPO_ID=...).
REPO_ID="${REPO_ID:-$(gh api "repos/$REPO" --jq .id 2>/dev/null \
  || curl -fsS "https://api.github.com/repos/$REPO" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')}"

say "APIs"
$G services enable iamcredentials.googleapis.com sts.googleapis.com

say "Workload Identity pool $POOL and provider $PROVIDER (repo $REPO, id $REPO_ID, main only)"
$G iam workload-identity-pools describe "$POOL" --location=global >/dev/null 2>&1 \
  || $G iam workload-identity-pools create "$POOL" --location=global --display-name="GitHub Actions"
CONDITION="assertion.repository_id == '$REPO_ID' && assertion.ref == 'refs/heads/main'"
MAPPING="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.repository_id=assertion.repository_id,attribute.ref=assertion.ref"
if $G iam workload-identity-pools providers describe "$PROVIDER" --location=global --workload-identity-pool="$POOL" >/dev/null 2>&1; then
  $G iam workload-identity-pools providers update-oidc "$PROVIDER" --location=global --workload-identity-pool="$POOL" \
    --attribute-mapping="$MAPPING" --attribute-condition="$CONDITION"
else
  $G iam workload-identity-pools providers create-oidc "$PROVIDER" --location=global --workload-identity-pool="$POOL" \
    --issuer-uri="https://token.actions.githubusercontent.com" \
    --attribute-mapping="$MAPPING" --attribute-condition="$CONDITION"
fi

say "service account $SA_NAME"
$G iam service-accounts describe "$SA" >/dev/null 2>&1 \
  || $G iam service-accounts create "$SA_NAME" --display-name="GitHub Actions deployer (GKE)"
$G iam service-accounts add-iam-policy-binding "$SA" --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/$POOL/attribute.repository_id/$REPO_ID" >/dev/null

say "roles for $SA_NAME"
M="serviceAccount:$SA"
$G artifacts repositories add-iam-policy-binding betterpaws --location="$REGION" \
  --member="$M" --role=roles/artifactregistry.writer >/dev/null
$G storage buckets add-iam-policy-binding "gs://${PROJECT_ID}-pulumi-state" \
  --member="$M" --role=roles/storage.objectAdmin >/dev/null
$G kms keys add-iam-policy-binding state --keyring=pulumi --location="$REGION" \
  --member="$M" --role=roles/cloudkms.cryptoKeyEncrypterDecrypter >/dev/null
for s in betterpaws-db-url betterpaws-session-key; do
  for r in roles/secretmanager.secretAccessor roles/secretmanager.viewer; do
    $G secrets add-iam-policy-binding "$s" --member="$M" --role="$r" >/dev/null
  done
done
for r in roles/container.developer roles/serviceusage.serviceUsageConsumer; do
  $G projects add-iam-policy-binding "$PROJECT_ID" --member="$M" --role="$r" --condition=None >/dev/null
done

say "models bucket gs://${PROJECT_ID}-models (approved scope-classifier versions; versioned, private)"
MODELS="gs://${PROJECT_ID}-models"
$G storage buckets describe "$MODELS" >/dev/null 2>&1 \
  || $G storage buckets create "$MODELS" --location="$REGION" --uniform-bucket-level-access --public-access-prevention
$G storage buckets update "$MODELS" --versioning
# CI writes new versions and approved.json; rag only reads. Neither can see the app bucket (pet photos) through this.
$G storage buckets add-iam-policy-binding "$MODELS" --member="$M" --role=roles/storage.objectAdmin >/dev/null
$G storage buckets add-iam-policy-binding "$MODELS" \
  --member="serviceAccount:bp-rag@${PROJECT_ID}.iam.gserviceaccount.com" --role=roles/storage.objectViewer >/dev/null

say "done. The workflow (.github/workflows/ci.yml, job deploy) uses:"
echo "  workload_identity_provider: projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/$POOL/providers/$PROVIDER"
echo "  service_account:            $SA"
