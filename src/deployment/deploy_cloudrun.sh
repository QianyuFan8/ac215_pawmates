#!/usr/bin/env bash
# Deploy BetterPaws to Cloud Run by hand, the way the course tutorial does (DEPLOY.md has every step).
# Run from the repository root on the team VM, signed in with `gcloud auth login` as a project owner,
# after src/deployment/setup_gcp.sh has run once.
#
#     bash src/deployment/deploy_cloudrun.sh first        first deployment: everything + database tables and demo case
#     bash src/deployment/deploy_cloudrun.sh all          later: build + push images, deploy everything, smoke test
#     bash src/deployment/deploy_cloudrun.sh api frontend redeploy only what changed (after `build`)
#
# Steps (run in the order given):
#   build      docker build the 5 images (linux/amd64) and push them to Artifact Registry, tagged with the git commit
#   chroma     bp-chromadb   private service  ChromaDB 0.6.3 with the knowledge base built into the image
#   rag        bp-rag        private service  hybrid retrieval + rerank + Gemini cited answers
#   kb         bp-kb-load    job              reload the KB into the RUNNING bp-chromadb instance (manual; not needed
#                                              normally: the chroma image already carries it, and a reload is lost
#                                              when Cloud Run replaces the instance)
#   api        bp-api        public service   FastAPI backend: agent, reports, Ask, groups (Cloud SQL, GCS, STT, Gemini)
#   frontend   bp-frontend   public service   web app; nginx forwards /api/ to bp-api
#   migrate    betterpaws-migrate job        apply database migrations ONLY (no demo data). Run deliberately.
#   migrate_check  betterpaws-migrate-check job  report whether the database matches this code; fails if behind
#   seed       betterpaws-seed job            schema + migrations + demo households (case01, case11-13) -> visit reports
#   urls       print the service URLs
#   ready_gate GET /health/ready and FAIL if the revision cannot serve (database or migrations behind)
#   smoke      curl the deployed API and FAIL on any non-2xx: health, ready, auth config, sign-in, me,
#              conditions, groups, users, ask
#   status     list the deployed services and jobs with their image tags
#   cleanup    delete the services and jobs and stop Cloud SQL (asks first)
#   first      = build chroma rag api frontend seed urls ready_gate smoke
#   all        = build chroma rag migrate_check api frontend urls ready_gate smoke
#
# `migrate` is NOT part of `all` or `first`: a deployment checks the schema, it never changes it. `all` runs
# migrate_check BEFORE `api`, so a database that is behind stops the deploy while the old bp-api revision
# still serves; run `migrate` yourself and then re-run `all`. (ready_gate, after `api`, would only notice once
# the new revision already had the traffic.) `first` has no migrate_check: on a fresh database `seed` creates
# the schema.
#
# Settings (environment variables): PROJECT_ID REGION TAG SEED_CASE SEED_USE_ASR SEED_RESET (1 = replay the case from scratch)
#   GOOGLE_CLIENT_ID  OAuth web client id for Sign in with Google (DEPLOY.md "Sign in with Google"); set = AUTH_MODE=google
#   AUTH_MODE         google | demo (anyone picks who they are); DEMO_LOGIN=1|0 offer the demo caregivers at sign-in
# -E so the ERR trap below is inherited by functions. Without it a failure inside a step would abort
# silently, and the step loop could not name which step died.
set -Eeuo pipefail

PROJECT_ID="${PROJECT_ID:-ac215-project-509923}"
REGION="${REGION:-us-central1}"
REGISTRY="${REGION}-docker.pkg.dev/${PROJECT_ID}/betterpaws"
BUCKET="${PROJECT_ID}-betterpaws"
CLOUDSQL="${PROJECT_ID}:${REGION}:betterpaws-pg"
SEED_CASE="${SEED_CASE:-case01+case11+case12+case13}"
SEED_USE_ASR="${SEED_USE_ASR:-0}"
SEED_RESET="${SEED_RESET:-0}"
# Sign in with Google: the OAuth web client "betterpaws-web" (DEPLOY.md "Sign in with Google"); not a secret.
# GOOGLE_CLIENT_ID= (empty) deploys the demo user switcher instead.
GOOGLE_CLIENT_ID="${GOOGLE_CLIENT_ID-950103066360-9v9on5rsei5ff6lc5ohlmplfgktrtft8.apps.googleusercontent.com}"
AUTH_MODE="${AUTH_MODE:-$([ -n "$GOOGLE_CLIENT_ID" ] && echo google || echo demo)}"
DEMO_LOGIN="${DEMO_LOGIN:-1}"
SESSION_SECRET_NAME=betterpaws-session-key
G="gcloud --project=$PROJECT_ID --quiet"
sa() { echo "$1@${PROJECT_ID}.iam.gserviceaccount.com"; }
url() { $G run services describe "$1" --region="$REGION" --format='value(status.url)'; }
say() { printf '\n== %s\n' "$*"; }

# Gemini on Vertex AI, called with the service's own service account (LLM_API_KEY=adc): no key anywhere
LLM_ENV="LLM_API_KEY=adc,LLM_MODEL=google/gemini-3.5-flash,LLM_BASE_URL=https://aiplatform.googleapis.com/v1/projects/${PROJECT_ID}/locations/global/endpoints/openapi"

usage() {
  sed -n '2,33p' "$0" | sed 's/^# \{0,1\}//' >&2
  echo "usage: bash src/deployment/deploy_cloudrun.sh <step> [step ...]" >&2
  exit 1
}

image_tag() {
  # the git commit, so every deployed revision can be traced to its code; uncommitted changes are flagged
  if [ -n "${TAG:-}" ]; then echo "$TAG"; return; fi
  local t; t=$(git rev-parse --short HEAD)
  if [ -n "$(git status --porcelain -- src db data knowledge_base)" ]; then t="${t}-dirty"; fi
  echo "$t"
}

build() {
  say "build + push 5 images to $REGISTRY (tag $TAG)"
  gcloud auth configure-docker "${REGION}-docker.pkg.dev" --quiet >/dev/null
  # chroma after data-processor: its Dockerfile builds the collection inside that image
  for S in api:api-service rag:rag-service data-processor:data-processor chroma:chromadb frontend:frontend-app; do
    local img=${S%%:*} dir=${S#*:}
    echo "-- $img  (src/$dir)"
    # context = repo root, like docker-compose.yml; Cloud Run runs linux/amd64
    docker build --platform linux/amd64 -f "src/$dir/Dockerfile" --build-arg GIT_SHA="$TAG" \
      --build-arg PROCESSOR_IMAGE="$REGISTRY/data-processor:$TAG" -t "$REGISTRY/$img:$TAG" .
    docker push "$REGISTRY/$img:$TAG"
  done
}

chroma() {
  # The vectors are part of the image (src/chromadb/Dockerfile), so a replaced or restarted instance starts
  # with the full collection. One warm instance keeps queries fast; max 1 keeps it to one copy.
  say "bp-chromadb (private; the knowledge base is built into the image)"
  $G run deploy bp-chromadb --region="$REGION" --image="$REGISTRY/chroma:$TAG" --port=8000 \
    --service-account="$(sa bp-chroma)" --no-allow-unauthenticated \
    --cpu=1 --memory=1Gi --min-instances=1 --max-instances=1 \
    --set-env-vars="ANONYMIZED_TELEMETRY=FALSE"
}

rag() {
  say "bp-rag (private; only bp-api may call it)"
  # 2 CPUs: the cross-encoder reranker scores 20 passages per question on CPU (about 3 s on 1 CPU).
  # LLM_REASONING_EFFORT=minimal: Gemini answers without a thinking phase (measured 2.4 s -> 1.1 s, same answers).
  # RAG_WARMUP=sync + --cpu-boost: load the models during startup, when the instance has full CPU (a background
  # warm-up only gets CPU while a request is running and took 257 s).
  # rag (and the kb job, which runs as bp-rag) may call chromadb
  $G run services add-iam-policy-binding bp-chromadb --region="$REGION" \
    --member="serviceAccount:$(sa bp-rag)" --role=roles/run.invoker >/dev/null
  $G run deploy bp-rag --region="$REGION" --image="$REGISTRY/rag:$TAG" --port=8002 \
    --service-account="$(sa bp-rag)" --no-allow-unauthenticated --cpu-boost \
    --cpu=2 --memory=2Gi --min-instances=0 --max-instances=2 --concurrency=10 --timeout=120 \
    --set-env-vars="CHROMA_URL=$(url bp-chromadb),RAG_COLLECTION=care_kb,RAG_MODE=rerank,RAG_MIN_SCORE=0.35,EMBED_BACKEND=default,SCOPE_MODE=hybrid,SCOPE_TAU=0.0,SCOPE_REQUIRED=1,SCOPE_STRATEGY=${SCOPE_STRATEGY:-full},ANONYMIZED_TELEMETRY=FALSE,LLM_REASONING_EFFORT=minimal,LOG_FORMAT=json,RAG_WARMUP=sync,${LLM_ENV}"
}

kb() {
  # Not part of first/all any more: the chroma image carries the KB. Kept for an emergency reload of the
  # running instance; that reload is lost the next time Cloud Run replaces the instance.
  say "bp-kb-load job: knowledge base -> chunks -> MiniLM embeddings -> the running bp-chromadb instance"
  # the data-processor image carries knowledge_base/docs (KB_DIR=/srv/kb/docs); outputs go to the job's own disk
  $G run jobs deploy bp-kb-load --region="$REGION" --image="$REGISTRY/data-processor:$TAG" \
    --service-account="$(sa bp-rag)" --command=sh --args="-c,python -m pipeline.chunk && python -m pipeline.embed_load" \
    --cpu=1 --memory=2Gi --task-timeout=900 --max-retries=1 \
    --set-env-vars="CHROMA_URL=$(url bp-chromadb),RAG_COLLECTION=care_kb,EMBED_BACKEND=default,ARTIFACTS_DIR=/tmp/artifacts,ANONYMIZED_TELEMETRY=FALSE"
  $G run jobs execute bp-kb-load --region="$REGION" --wait
}

api_env() {
  echo "GOOGLE_CLOUD_PROJECT=${PROJECT_ID},STORAGE_BACKEND=gcs,GCS_BUCKET=${BUCKET},STT_BACKEND=google,STT_LOCATION=global,STT_MODEL=long,RAG_URL=$(url bp-rag),REPORT_SUMMARY=counts+llm,APP_TZ=America/New_York,ARTIFACTS_DIR=/tmp/artifacts,LOG_FORMAT=json,${LLM_ENV},AUTH_MODE=${AUTH_MODE},DEMO_LOGIN=${DEMO_LOGIN},GOOGLE_CLIENT_ID=${GOOGLE_CLIENT_ID}"
}

api_secrets() {
  # the session key only where sign-in is on: a demo deployment does not need the secret to exist
  local s="DATABASE_URL=betterpaws-db-url:latest"
  [ "$AUTH_MODE" = google ] && s="${s},SESSION_SECRET=${SESSION_SECRET_NAME}:latest"
  echo "$s"
}

api() {
  say "bp-api (public: the backend the web app and curl call)"
  $G run services add-iam-policy-binding bp-rag --region="$REGION" \
    --member="serviceAccount:$(sa bp-api)" --role=roles/run.invoker >/dev/null
  # --no-invoker-iam-check = anyone with the URL can call it (the tutorial's "Allow public access")
  $G run deploy bp-api --region="$REGION" --image="$REGISTRY/api:$TAG" --port=8000 \
    --service-account="$(sa bp-api)" --no-invoker-iam-check \
    --cpu=1 --memory=1Gi --min-instances=0 --max-instances=3 --concurrency=20 --timeout=300 \
    --add-cloudsql-instances="$CLOUDSQL" \
    --set-env-vars="$(api_env)" \
    --set-secrets="$(api_secrets)"
}

frontend() {
  say "bp-frontend (public: the web app)"
  # DNS_RESOLVER: Cloud Run has no Docker DNS; nginx resolves the bp-api host through the metadata server
  $G run deploy bp-frontend --region="$REGION" --image="$REGISTRY/frontend:$TAG" --port=8080 \
    --service-account="$(sa bp-frontend)" --no-invoker-iam-check \
    --cpu=1 --memory=256Mi --min-instances=0 --max-instances=2 --timeout=300 \
    --set-env-vars="API_URL=$(url bp-api),DNS_RESOLVER=169.254.169.254"
}

migrate() {
  say "betterpaws-migrate job: apply database migrations to Cloud SQL (schema only, no demo data)"
  $G run jobs deploy betterpaws-migrate --region="$REGION" --image="$REGISTRY/api:$TAG" \
    --service-account="$(sa bp-api)" --command=python --args="-m,app.scripts.migrate" \
    --cpu=1 --memory=512Mi --task-timeout=600 --max-retries=0 \
    --set-cloudsql-instances="$CLOUDSQL" \
    --set-env-vars="$(api_env)" \
    --set-secrets="DATABASE_URL=betterpaws-db-url:latest"
  $G run jobs execute betterpaws-migrate --region="$REGION" --wait
}

migrate_check() {
  say "betterpaws-migrate job (--check): is the database up to date with this code?"
  $G run jobs deploy betterpaws-migrate-check --region="$REGION" --image="$REGISTRY/api:$TAG" \
    --service-account="$(sa bp-api)" --command=python --args="-m,app.scripts.migrate,--check" \
    --cpu=1 --memory=512Mi --task-timeout=300 --max-retries=0 \
    --set-cloudsql-instances="$CLOUDSQL" \
    --set-env-vars="$(api_env)" \
    --set-secrets="DATABASE_URL=betterpaws-db-url:latest"
  if ! $G run jobs execute betterpaws-migrate-check --region="$REGION" --wait; then
    cat <<'MSG'

   The database is behind this code (or the check could not run; the job's log says which). Nothing has
   been deployed past this point, so the running bp-api revision is untouched. Apply the migrations
   explicitly, then deploy again:

       bash src/deployment/deploy_cloudrun.sh migrate
       bash src/deployment/deploy_cloudrun.sh all

MSG
    return 1
  fi
}

seed() {
  say "betterpaws-seed job: schema + demo user/pet + case ${SEED_CASE} -> agent -> Cloud SQL -> visit report (first deploy only)"
  $G run jobs deploy betterpaws-seed --region="$REGION" --image="$REGISTRY/api:$TAG" \
    --service-account="$(sa bp-api)" --command=python --args="-m,app.scripts.seed" \
    --cpu=1 --memory=1Gi --task-timeout=900 --max-retries=0 \
    --set-cloudsql-instances="$CLOUDSQL" \
    --set-env-vars="$(api_env),SEED_CASE=${SEED_CASE},SEED_USE_ASR=${SEED_USE_ASR},SEED_RESET=${SEED_RESET}" \
    --set-secrets="DATABASE_URL=betterpaws-db-url:latest"
  $G run jobs execute betterpaws-seed --region="$REGION" --wait
}

urls() {
  say "URLs"
  echo "web app : $(url bp-frontend)"
  echo "API     : $(url bp-api)        (interactive docs: $(url bp-api)/docs)"
  echo "private : bp-rag $(url bp-rag) | bp-chromadb $(url bp-chromadb)"
}

# curl that reports its status and fails the script on anything that is not 2xx. The old smoke test used
# plain `curl -sS`, so a 500 printed "Internal Server Error" and the deployment was reported as finished.
check() {
  local label="$1" expect="$2"; shift 2
  local code body
  body=$(curl -sS -o /tmp/bp_smoke.out -w '%{http_code}' "$@") || { echo "   $label  REQUEST FAILED"; return 1; }
  code="$body"
  if [ "$code" != "$expect" ]; then
    echo "   $label  HTTP $code (expected $expect)"
    head -c 300 /tmp/bp_smoke.out; echo
    return 1
  fi
  echo "   $label  HTTP $code"
  return 0
}

ready_gate() {
  local A; A=$(url bp-api)
  say "readiness gate: $A/health/ready"
  if ! check "/health/ready" 200 --max-time 90 "$A/health/ready"; then
    cat <<'MSG'

   The revision is deployed but NOT ready. If the body above says "schema": "behind",
   the database is missing migrations this code needs. Apply them explicitly:

       bash src/deployment/deploy_cloudrun.sh migrate

   Migrations are never applied automatically by a deployment.
MSG
    return 1
  fi
}

smoke() {
  local A; A=$(url bp-api)
  local fails=0
  say "smoke test against $A"
  local jar body; jar=$(mktemp); body=$(mktemp)
  check "GET  /health            " 200 --max-time 60 "$A/health"                || fails=$((fails+1))
  check "GET  /health/ready      " 200 --max-time 90 "$A/health/ready"          || fails=$((fails+1))
  check "GET  /api/auth/config   " 200 --max-time 60 "$A/api/auth/config"       || fails=$((fails+1))
  # With AUTH_MODE=google an unauthenticated /api/me is *supposed* to be 401, so asserting 200 on it would
  # fail a healthy deployment. Check password sign-in when the demo credential is available.
  if [ "$AUTH_MODE" = google ]; then
    check "GET  /api/me (no auth)  " 401 --max-time 60 "$A/api/me"              || fails=$((fails+1))
    check "POST /api/auth/demo     " 404 --max-time 60 -X POST "$A/api/auth/demo" \
          -H 'Content-Type: application/json' -d '{"user_id":"u_rita"}'          || fails=$((fails+1))
    if [ -z "${BETTERPAWS_DEMO_PASSWORD:-}" ]; then
      say "Authenticated smoke checks skipped (BETTERPAWS_DEMO_PASSWORD is unset)"
    else
      python3 -c 'import json, os; print(json.dumps({"email": "demo_rita@betterpaws.com", "password": os.environ["BETTERPAWS_DEMO_PASSWORD"]}))' >"$body"
      check "POST /api/auth/password" 200 --max-time 60 -c "$jar" -X POST "$A/api/auth/password" \
            -H 'Content-Type: application/json' --data-binary "@$body"         || fails=$((fails+1))
    fi
  else
    check "GET  /api/demo/users    " 200 --max-time 60 "$A/api/demo/users"      || fails=$((fails+1))
  fi
  if [ "$AUTH_MODE" != google ] || [ -n "${BETTERPAWS_DEMO_PASSWORD:-}" ]; then
    check "GET  /api/me            " 200 --max-time 60 -b "$jar" "$A/api/me"    || fails=$((fails+1))
    check "GET  /api/conditions    " 200 --max-time 60 -b "$jar" "$A/api/conditions" || fails=$((fails+1))
    check "GET  /api/groups        " 200 --max-time 60 -b "$jar" "$A/api/groups" || fails=$((fails+1))
    check "POST /api/ask           " 200 --max-time 120 -b "$jar" -X POST "$A/api/ask" \
          -H 'Content-Type: application/json' \
          -d '{"question":"How much water should a cat with kidney disease drink?"}' || fails=$((fails+1))
  fi
  rm -f "$jar" "$body"
  if [ "$fails" -gt 0 ]; then
    say "SMOKE TEST FAILED: $fails check(s) did not pass"
    return 1
  fi
  say "smoke test passed"
}

status() {
  say "services"
  $G run services list --region="$REGION" --format='table(metadata.name,status.url,spec.template.spec.containers[0].image.basename())'
  say "jobs"
  $G run jobs list --region="$REGION"
}

cleanup() {
  say "cleanup: deletes bp-frontend bp-api bp-rag bp-chromadb, jobs bp-kb-load betterpaws-seed; stops Cloud SQL"
  echo "Images, the bucket, the database contents and the service accounts are kept."
  read -r -p "Type yes to continue: " ok || ok=""      # errexit is live here now: a closed stdin is "no"
  [ "$ok" = "yes" ] || { echo "cancelled"; return; }
  for S in bp-frontend bp-api bp-rag bp-chromadb; do $G run services delete "$S" --region="$REGION" || true; done
  for J in bp-kb-load betterpaws-seed; do $G run jobs delete "$J" --region="$REGION" || true; done
  $G sql instances patch betterpaws-pg --activation-policy=NEVER || true
  echo "To start the database again: gcloud sql instances patch betterpaws-pg --activation-policy=ALWAYS"
}

[ $# -gt 0 ] || usage
[ -f src/deployment/deploy_cloudrun.sh ] || { echo "run this from the repository root" >&2; exit 1; }
TAG=$(image_tag)
case "$TAG" in *-dirty) echo "note: uncommitted changes under src/ db/ data/ knowledge_base/ - image tag $TAG";; esac
STEPS=()
for a in "$@"; do
  case "$a" in
    first) STEPS+=(build chroma rag api frontend seed urls ready_gate smoke) ;;
    all) STEPS+=(build chroma rag migrate_check api frontend urls ready_gate smoke) ;;
    build|chroma|rag|kb|api|frontend|migrate|migrate_check|ready_gate|seed|urls|smoke|status|cleanup) STEPS+=("$a") ;;
    *) echo "unknown step: $a" >&2; usage ;;
  esac
done
# `"$s" || { ...; exit 1; }` looks like it fails fast and does the opposite: a function called as the left
# side of `||` runs with errexit DISABLED for its whole body, so a failed `docker build` did not stop
# build(), the `docker push` on the next line ran anyway and pushed whatever already carried that tag, the
# remaining three images built and pushed, and the function returned the status of its LAST command -- 0.
# `deploy_cloudrun.sh all` then deployed a stale image and exited 0.
#
# A plain call keeps errexit live inside the step, so the first failing command stops everything. The ERR
# trap is only there to name the step on the way out; `exit 1` is what the failure itself already does.
CURRENT_STEP=""
trap 'echo; echo "STEP FAILED: ${CURRENT_STEP:-?} (command: $BASH_COMMAND)" >&2' ERR
for s in "${STEPS[@]}"; do
  CURRENT_STEP=$s
  "$s"
done
trap - ERR
