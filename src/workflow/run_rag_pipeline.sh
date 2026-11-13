#!/usr/bin/env bash
# Run the RAG data pipeline (collect -> preprocess -> index -> evaluate) on Vertex AI Pipelines. Run from the
# repository root. One-time project setup is shared with the scope pipeline: `bash src/workflow/run_pipeline.sh setup`.
#
#     bash src/workflow/run_rag_pipeline.sh all       build + push + submit + wait
#     bash src/workflow/run_rag_pipeline.sh build     build data-collector, data-processor, rag (linux/amd64)
#     bash src/workflow/run_rag_pipeline.sh push      push the three images to REGISTRY
#     bash src/workflow/run_rag_pipeline.sh compile   compile to artifacts/workflow/rag_pipeline.yaml; no cloud access
#     bash src/workflow/run_rag_pipeline.sh submit    submit one run and wait for it
#     bash src/workflow/run_rag_pipeline.sh status    list recent pipeline runs
#     bash src/workflow/run_rag_pipeline.sh fetch     download the latest run's evaluation
#     bash src/workflow/run_rag_pipeline.sh local     build, then run the four steps with docker on this machine
#
# Settings (environment variables): PROJECT_ID REGION BUCKET TAG RUN_NAME NO_CACHE RAG_GATE_MODE MIN_HIT4 MIN_MRR
#   WORKDIR (local only; default artifacts/workflow/rag-local)
#
# Images are built locally with docker and pushed, rather than with Cloud Build: the rag and data-processor
# images share most layers with the ones deploy_cloudrun.sh already pushed, so a push uploads only what changed.
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-ac215-project-509923}"
REGION="${REGION:-us-central1}"
REGISTRY="${REGION}-docker.pkg.dev/${PROJECT_ID}/betterpaws"
BUCKET="${BUCKET:-${PROJECT_ID}-vertex}"
OUT="artifacts/workflow"
G="gcloud --project=$PROJECT_ID --quiet"
# image name : source folder
SERVICES="data-collector:data-collector data-processor:data-processor rag:rag-service"
say() { printf '\n== %s\n' "$*"; }
usage() { sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 1; }

image_tag() {
  if [ -n "${TAG:-}" ]; then echo "$TAG"; return; fi
  local t; t=$(git rev-parse --short HEAD)
  if [ -n "$(git status --porcelain -- src knowledge_base)" ]; then t="${t}-dirty"; fi
  echo "$t"
}

wf() { ( cd src/workflow && uv run --python 3.11 python rag_pipeline.py "$@" ); }

build() {
  local s
  for s in $SERVICES; do
    say "docker build $REGISTRY/${s%%:*}:$TAG (linux/amd64)"
    docker build --platform linux/amd64 -f "src/${s##*:}/Dockerfile" --build-arg GIT_SHA="$TAG" \
      -t "$REGISTRY/${s%%:*}:$TAG" .
  done
}

push() {
  local s
  gcloud auth configure-docker "${REGION}-docker.pkg.dev" --quiet >/dev/null 2>&1 || true
  for s in $SERVICES; do
    say "docker push $REGISTRY/${s%%:*}:$TAG"
    docker push "$REGISTRY/${s%%:*}:$TAG"
  done
}

compile() {
  say "compile -> $OUT/rag_pipeline.yaml"
  mkdir -p "$OUT"
  wf compile --registry "$REGISTRY" --tag "$TAG" --out "../../$OUT/rag_pipeline.yaml"
}

submit() {
  say "submit to Vertex AI Pipelines in $REGION"
  mkdir -p "$OUT"
  wf run --project "$PROJECT_ID" --region "$REGION" --bucket "$BUCKET" \
     --registry "$REGISTRY" --tag "$TAG" --out "../../$OUT/rag_pipeline.yaml" \
     ${RUN_NAME:+--run-name "$RUN_NAME"} ${NO_CACHE:+--no-cache} --wait
}

status() {
  ( cd src/workflow && uv run --python 3.11 python pipeline.py status --project "$PROJECT_ID" --region "$REGION" )
}

fetch() {
  say "evaluation of the most recent RAG run"
  local root="gs://$BUCKET/pipeline-root" latest dir
  latest=$($G storage ls "$root/**/retrieval/eval.json" 2>/dev/null | tail -1)
  [ -z "$latest" ] && { echo "  no retrieval/eval.json under $root yet"; return 0; }
  dir=$(dirname "$(dirname "$latest")")
  echo "  $dir"
  mkdir -p "$OUT/rag-run"
  $G storage cp -r "$dir/retrieval" "$dir/gate.json" "$OUT/rag-run/"
  echo "  -> $OUT/rag-run/"
}

local_run() {
  build
  wf local --registry "$REGISTRY" --tag "$TAG" --workdir "${WORKDIR:-$PWD/$OUT/rag-local}"
}

[ $# -eq 0 ] && usage
TAG="$(image_tag)"
for step in "$@"; do
  case "$step" in
    build) build ;;
    push) push ;;
    compile) compile ;;
    submit) submit ;;
    status) status ;;
    fetch) fetch ;;
    local) local_run ;;
    all) build; push; compile; submit ;;
    *) echo "unknown step: $step" >&2; usage ;;
  esac
done
