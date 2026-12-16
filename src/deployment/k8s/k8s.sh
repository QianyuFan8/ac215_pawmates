#!/usr/bin/env bash
# BetterPaws on Kubernetes (GKE Autopilot) with Pulumi. DEPLOY_K8S.md has every step.
# Run inside the deployment container, from the repository root:
#
#     docker compose --profile deploy run --rm deployment
#     bash src/deployment/k8s/k8s.sh setup          once: APIs, Pulumi state bucket, KMS key, the `prod` stack
#     bash src/deployment/k8s/k8s.sh up             create or update the cluster and the app (images tagged TAG)
#
# Steps:
#   setup        enable the APIs; create the versioned state bucket gs://<project>-pulumi-state and the Cloud KMS
#                key that encrypts the secrets in the state; log Pulumi in; create the stack. Safe to re-run.
#   preview      what `up` would change, without changing anything
#   up           pulumi up with dbJob=check: the Job checks the schema, and the api only rolls out if it passes
#   migrate      pulumi up with dbJob=migrate: apply database migrations first (no demo data). Run deliberately.
#   seed         pulumi up with dbJob=seed: schema + migrations + demo households (a fresh database only)
#   credentials  point kubectl at the cluster
#   status       pods, services, Ingress, certificate, stack outputs
#   scale D N    kubectl scale deployment D (frontend | api | rag) to N replicas and wait (the manual scaling demo;
#                the next `up` puts back the replicas in Pulumi.prod.yaml)
#   smoke        curl the public URL and FAIL on any unexpected status
#   destroy      delete the cluster, the IP and the app (asks first; Cloud SQL, buckets and images stay)
#
# Settings (environment variables): PROJECT_ID REGION TAG (default: the git commit, as deploy_cloudrun.sh build)
set -Eeuo pipefail

PROJECT_ID="${PROJECT_ID:-ac215-project-509923}"
REGION="${REGION:-us-central1}"
STACK="${STACK:-prod}"
STATE_BUCKET="${PROJECT_ID}-pulumi-state"
KMS_KEY="projects/${PROJECT_ID}/locations/${REGION}/keyRings/pulumi/cryptoKeys/state"
APPROVED_MODEL="gs://${PROJECT_ID}-models/models/scope/approved.json"   # written by CI when a retrain passes the gate
NS=betterpaws
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
G="gcloud --project=$PROJECT_ID --quiet"
say() { printf '\n== %s\n' "$*"; }
trap 'say "FAILED at line $LINENO: $BASH_COMMAND"' ERR

image_tag() {
  if [ -n "${TAG:-}" ]; then echo "$TAG"; return; fi
  git -C "$HERE" rev-parse --short HEAD
}

pulumi_() { (cd "$HERE" && pulumi --non-interactive --stack "$STACK" "$@"); }

login() {
  export PULUMI_SKIP_UPDATE_CHECK=1
  pulumi login --cloud-url "gs://$STATE_BUCKET" >/dev/null
}

setup() {
  say "enable APIs"
  $G services enable container.googleapis.com compute.googleapis.com cloudkms.googleapis.com storage.googleapis.com
  say "Pulumi state bucket gs://$STATE_BUCKET (versioned, private)"
  if ! $G storage buckets describe "gs://$STATE_BUCKET" >/dev/null 2>&1; then
    $G storage buckets create "gs://$STATE_BUCKET" --location="$REGION" \
      --uniform-bucket-level-access --public-access-prevention
  fi
  $G storage buckets update "gs://$STATE_BUCKET" --versioning
  say "KMS key for the secrets in the state"
  $G kms keyrings describe pulumi --location="$REGION" >/dev/null 2>&1 \
    || $G kms keyrings create pulumi --location="$REGION"
  $G kms keys describe state --keyring=pulumi --location="$REGION" >/dev/null 2>&1 \
    || $G kms keys create state --keyring=pulumi --location="$REGION" --purpose=encryption
  login
  say "stack $STACK"
  (cd "$HERE" && { pulumi stack select "$STACK" 2>/dev/null \
                   || pulumi stack init "$STACK" --secrets-provider="gcpkms://$KMS_KEY"; })
}

check_images() {
  local tag="$1" img
  for img in api rag chroma frontend; do
    $G artifacts docker images describe "${REGION}-docker.pkg.dev/${PROJECT_ID}/betterpaws/${img}:${tag}" >/dev/null \
      || { echo "image $img:$tag is not in Artifact Registry: run deploy_cloudrun.sh build first"; return 1; }
  done
}

clear_failed_schema_job() {   # $1 = check | migrate | seed, $2 = image tag
  # The Job is named after the image tag (infra.py), so a retry of the same commit meets the Job that failed, and
  # Kubernetes refuses to patch a Job's template. Delete it only if it failed (never a running or succeeded one);
  # refresh_schema_job then drops it from the state and `pulumi up` runs the check again.
  local job="db-$1-$2"
  job="${job:0:63}"; job="${job%%-}"
  credentials 2>/dev/null || return 0          # no cluster yet: nothing to clear
  local failed
  failed=$(kubectl -n "$NS" get job "$job" --ignore-not-found -o jsonpath='{.status.failed}' 2>/dev/null || true)
  if [ "${failed:-0}" -gt 0 ]; then
    say "the schema Job $job failed on an earlier attempt: deleting it so this attempt runs the check again"
    kubectl -n "$NS" delete job "$job" --wait=true
  fi
}

refresh_schema_job() {
  # A failed schema Job can be removed outside Pulumi before a deployment retry.
  # Reconcile that Job's state so the retry creates it instead of patching a stale object.
  local urn
  urn=$(pulumi_ stack export | python3 -c '
import json, sys
resources = json.load(sys.stdin)["deployment"].get("resources") or []
print(next((r["urn"] for r in resources
            if r["urn"].endswith("::kubernetes:batch/v1:Job::db-job")), ""))
')
  if [ -n "$urn" ]; then
    pulumi_ refresh --target "$urn" --yes
  fi
}

deploy() {   # $1 = check | migrate | seed, $2 = up | preview
  local tag; tag=$(image_tag)
  login
  # preview pulls nothing, so it may run before the images are built; up may not
  if [ "$2" = preview ]; then check_images "$tag" || echo "(preview only: build the images before up)"
  else check_images "$tag"; fi
  say "pulumi $2 (images $tag, dbJob=$1)"
  pulumi_ config set imageTag "$tag"
  pulumi_ config set dbJob "$1"
  approved_model
  if [ "$2" = preview ]; then
    pulumi_ preview --diff
  else
    clear_failed_schema_job "$1" "$tag"
    refresh_schema_job
    pulumi_ up --yes
  fi
}

approved_model() {
  # rag is pinned to the exact approved classifier version (URI + sha256), so the stack records which model runs.
  # No approved.json yet = rag uses the copy in its image.
  local json
  if json=$($G storage cat "$APPROVED_MODEL" 2>/dev/null); then
    local v u h
    read -r v u h < <(printf '%s' "$json" | python3 -c \
      'import json,sys; a=json.load(sys.stdin); print(a["version"], a["uri"], a["sha256"])')
    say "scope classifier: approved version $v"
    pulumi_ config set --path scopeModel.version "$v"
    pulumi_ config set --path scopeModel.uri "$u"
    pulumi_ config set --path scopeModel.sha256 "$h"
  else
    say "scope classifier: no $APPROVED_MODEL, rag uses the copy in its image"
    pulumi_ config rm scopeModel 2>/dev/null || true
  fi
}

credentials() {
  $G container clusters get-credentials betterpaws --region="$REGION" >/dev/null
}

status() {
  credentials
  kubectl -n "$NS" get deployments,pods,services,ingress,jobs -o wide
  kubectl -n "$NS" get managedcertificate betterpaws-cert -o jsonpath='{"certificate: "}{.status.certificateStatus}{"\n"}'
  login; pulumi_ stack output
}

scale() {
  local d="${1:?scale needs a deployment: frontend, api or rag}" n="${2:?scale needs a replica count}"
  credentials
  say "scale $d to $n"
  kubectl -n "$NS" scale "deployment/$d" --replicas="$n"
  kubectl -n "$NS" rollout status "deployment/$d" --timeout=10m
  kubectl -n "$NS" get pods -l "app=$d" -o wide
}

SMOKE_RETRY_SECONDS="${SMOKE_RETRY_SECONDS:-180}"
check() {   # label, expected status, curl args...
  # Right after a rollout the load balancer can still answer 5xx (or nothing) while it switches to the new pods.
  # Those are retried for up to SMOKE_RETRY_SECONDS; any other wrong status fails at once.
  local label="$1" want="$2"; shift 2
  local got deadline=$((SECONDS + SMOKE_RETRY_SECONDS))
  while :; do
    got=$(curl -s -o /dev/null -w '%{http_code}' "$@" || true)
    [ "$got" = "$want" ] && { echo "  ok   $label $got"; return 0; }
    case "$got" in 5??|000) [ "$SECONDS" -lt "$deadline" ] && { echo "  ...  $label got $got, retrying"; sleep 10; continue; } ;; esac
    echo "  FAIL $label got $got, want $want"; return 1
  done
}

smoke() {
  login
  local A; A=$(pulumi_ stack output url)
  local fails=0 jar body; jar=$(mktemp); body=$(mktemp)
  say "smoke test against $A (the certificate can take up to an hour after the first up)"
  check "GET  /                  " 200 --max-time 30 "$A/"                       || fails=$((fails+1))
  check "GET  /api/auth/config   " 200 --max-time 60 "$A/api/auth/config"        || fails=$((fails+1))
  check "GET  /api/me (no auth)  " 401 --max-time 60 "$A/api/me"                 || fails=$((fails+1))
  check "POST /api/auth/demo     " 404 --max-time 60 -X POST "$A/api/auth/demo" \
        -H 'Content-Type: application/json' -d '{"user_id":"u_rita"}'           || fails=$((fails+1))
  if [ -n "${BETTERPAWS_DEMO_PASSWORD:-}" ]; then
    python3 -c 'import json, os; print(json.dumps({"email": "demo_rita@betterpaws.com", "password": os.environ["BETTERPAWS_DEMO_PASSWORD"]}))' >"$body"
    check "POST /api/auth/password" 200 --max-time 60 -c "$jar" -X POST "$A/api/auth/password" \
          -H 'Content-Type: application/json' --data-binary "@$body"           || fails=$((fails+1))
    check "GET  /api/me            " 200 --max-time 60 -b "$jar" "$A/api/me"     || fails=$((fails+1))
    check "GET  /api/groups        " 200 --max-time 60 -b "$jar" "$A/api/groups" || fails=$((fails+1))
    check "POST /api/ask           " 200 --max-time 120 -b "$jar" -X POST "$A/api/ask" \
          -H 'Content-Type: application/json' \
          -d '{"question":"How much water should a cat with kidney disease drink?"}' || fails=$((fails+1))
  else
    say "Authenticated smoke checks skipped (BETTERPAWS_DEMO_PASSWORD is unset)"
  fi
  rm -f "$jar" "$body"
  [ "$fails" -eq 0 ] || { say "SMOKE TEST FAILED: $fails check(s)"; return 1; }
  say "smoke test passed"
}

destroy() {
  login
  read -r -p "Delete the GKE cluster, its IP and everything in it (Cloud SQL, buckets, images stay)? [y/N] " a
  [ "$a" = y ] || { echo "nothing deleted"; return 0; }
  pulumi_ destroy --yes
}

[ $# -gt 0 ] || { sed -n '2,25p' "$0"; exit 1; }
case "$1" in
  setup) setup ;;
  preview) deploy check preview ;;
  up) deploy check up ;;
  migrate) deploy migrate up ;;
  seed) deploy seed up ;;
  credentials) credentials ;;
  status) status ;;
  scale) shift; scale "$@" ;;
  smoke) smoke ;;
  destroy) destroy ;;
  *) echo "unknown step $1"; sed -n '2,25p' "$0"; exit 1 ;;
esac
