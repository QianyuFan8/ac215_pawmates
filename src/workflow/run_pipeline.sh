#!/usr/bin/env bash
# Run the scope-classifier training pipeline on Vertex AI Pipelines. Run from the repository root, signed in
# with `gcloud auth login` as a project owner.
#
#     bash src/workflow/run_pipeline.sh all           setup + build + submit + wait
#     bash src/workflow/run_pipeline.sh setup         enable the APIs, create the registry repo and bucket
#     bash src/workflow/run_pipeline.sh build         Cloud Build the training image (linux/amd64)
#     bash src/workflow/run_pipeline.sh compile       compile the pipeline to YAML; no cloud access needed
#     bash src/workflow/run_pipeline.sh submit        submit one run and wait for it
#     bash src/workflow/run_pipeline.sh status        list recent pipeline runs
#     bash src/workflow/run_pipeline.sh fetch         download the artifacts of the latest run
#     bash src/workflow/run_pipeline.sh local         run the three stages in the image, on this machine
#
# Steps, in the order `all` runs them:
#   setup    services enable, artifacts repositories create, storage buckets create. Idempotent.
#   build    gcloud builds submit -> REGISTRY/model-training:TAG. Cloud Build because Vertex runs amd64 and
#            this is usually an arm64 laptop; `docker build --platform linux/amd64` works too, under QEMU.
#   compile  src/workflow/pipeline.py compile -> artifacts/workflow/scope_pipeline.yaml
#   submit   src/workflow/pipeline.py run --wait
#
# Settings (environment variables): PROJECT_ID REGION TAG BUCKET WANDB_MODE WANDB_PROJECT RUN_NAME NO_CACHE
#   MIN_RESTRICTED_RECALL (default 0.5: evaluate fails the run below it, as in the recorded run)
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-ac215-project-509923}"
REGION="${REGION:-us-central1}"
REGISTRY="${REGION}-docker.pkg.dev/${PROJECT_ID}/betterpaws"
BUCKET="${BUCKET:-${PROJECT_ID}-vertex}"
IMAGE_NAME="model-training"
WANDB_MODE="${WANDB_MODE:-offline}"
WANDB_PROJECT="${WANDB_PROJECT:-betterpaws-scope-classifier}"
OUT="artifacts/workflow"
G="gcloud --project=$PROJECT_ID --quiet"
say() { printf '\n== %s\n' "$*"; }

usage() { sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 1; }

image_tag() {
  # the git commit, so a pipeline run can be traced to the exact code that produced it
  if [ -n "${TAG:-}" ]; then echo "$TAG"; return; fi
  local t; t=$(git rev-parse --short HEAD)
  if [ -n "$(git status --porcelain -- src data knowledge_base tools)" ]; then t="${t}-dirty"; fi
  echo "$t"
}

wf() { ( cd src/workflow && uv run --python 3.11 python pipeline.py "$@" ); }

setup() {
  say "enable APIs on $PROJECT_ID"
  # Enable only what is missing: listing needs viewer, enabling needs serviceusage.services.enable, so a
  # project whose APIs are already on can be set up without that permission.
  local api enabled missing=()
  enabled="$($G services list --enabled --format='value(config.name)')"
  for api in aiplatform.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com \
             storage.googleapis.com compute.googleapis.com; do
    grep -qx "$api" <<<"$enabled" || missing+=("$api")
  done
  if [ ${#missing[@]} -gt 0 ]; then $G services enable "${missing[@]}"; else echo "  all enabled"; fi
  say "artifact registry repo $REGISTRY"
  $G artifacts repositories describe betterpaws --location="$REGION" >/dev/null 2>&1 ||
    $G artifacts repositories create betterpaws --repository-format=docker --location="$REGION" \
       --description="BetterPaws container images"
  say "bucket gs://$BUCKET"
  $G storage buckets describe "gs://$BUCKET" >/dev/null 2>&1 ||
    $G storage buckets create "gs://$BUCKET" --location="$REGION" --uniform-bucket-level-access
  local num; num="$($G projects describe "$PROJECT_ID" --format='value(projectNumber)')"
  # Vertex runs each step as this service account; it needs to read the image and read/write the bucket.
  local sa="${num}-compute@developer.gserviceaccount.com"
  say "step service account $sa"
  $G projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$sa" \
     --role=roles/aiplatform.user --condition=None >/dev/null
  $G storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$sa" \
     --role=roles/storage.objectAdmin >/dev/null
  # The Vertex *service agent* pulls the image before any step runs, and it is a different account from the
  # one the steps run as. Without this the run is created and then fails immediately with
  # "does not have permission to access Artifact Registry repository" - which reads like a bug in the
  # pipeline and is not.
  local agent="service-${num}@gcp-sa-aiplatform-cc.iam.gserviceaccount.com"
  say "service agent $agent"
  # On the repository when we may (needs artifactregistry.admin); otherwise on the project, which
  # projectIamAdmin can grant and which covers the repository too.
  $G artifacts repositories add-iam-policy-binding betterpaws --location="$REGION" \
     --member="serviceAccount:$agent" --role=roles/artifactregistry.reader >/dev/null 2>&1 ||
    $G projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$agent" \
       --role=roles/artifactregistry.reader --condition=None >/dev/null
  echo "  ok"
}

build() {
  # Via cloudbuild.yaml, not `--tag`: `--tag` requires a Dockerfile at the root of the build context and
  # ours is at src/model-training/Dockerfile, so it fails with "Dockerfile required when specifying --tag".
  # The config also lets GIT_SHA reach the image, which `--tag` cannot do.
  say "Cloud Build $REGISTRY/$IMAGE_NAME:$TAG (linux/amd64)"
  $G builds submit --config=src/workflow/cloudbuild.yaml --timeout=30m \
     --substitutions=_IMAGE="$REGISTRY/$IMAGE_NAME:$TAG",_GIT_SHA="$TAG"
  $G artifacts docker images describe "$REGISTRY/$IMAGE_NAME:$TAG" --format='value(image_summary.digest)'
}

compile() {
  say "compile -> $OUT/scope_pipeline.yaml"
  mkdir -p "$OUT"
  wf compile --image "$REGISTRY/$IMAGE_NAME:$TAG" --out "../../$OUT/scope_pipeline.yaml"
}

submit() {
  say "submit to Vertex AI Pipelines in $REGION"
  mkdir -p "$OUT"
  wf run --project "$PROJECT_ID" --region "$REGION" --bucket "$BUCKET" \
     --image "$REGISTRY/$IMAGE_NAME:$TAG" --out "../../$OUT/scope_pipeline.yaml" \
     --wandb-mode "$WANDB_MODE" --wandb-project "$WANDB_PROJECT" \
     ${RUN_NAME:+--run-name "$RUN_NAME"} ${NO_CACHE:+--no-cache} --wait
}

status() {
  # through the SDK: `gcloud ai pipeline-jobs` does not exist in every gcloud version
  say "recent pipeline runs"
  wf status --project "$PROJECT_ID" --region "$REGION"
}

fetch() {
  say "artifacts of the most recent run"
  local root="gs://$BUCKET/pipeline-root"
  # grep -v wandb: an offline W&B run directory also contains a results.json, and it is ZERO BYTES -
  # wandb saves files by symlinking them, and gcsfuse has no symlinks, so the copy lands empty. The real
  # file is its sibling in the step's output directory.
  local latest
  latest=$($G storage ls "$root/**/results.json" 2>/dev/null | grep -v '/wandb/' | tail -1)
  [ -z "$latest" ] && { echo "  no results.json under $root yet"; return 0; }
  local dir; dir=$(dirname "$latest")
  echo "  $dir"
  mkdir -p "$OUT/run"
  $G storage cp "$dir/results.json" "$dir/metrics.json" "$dir/scope_model.json" "$OUT/run/"
  echo "  -> $OUT/run/"
}

local_run() {
  # The same three containers the pipeline runs, on this machine, writing to ./artifacts/workflow/local.
  # Proves the image before paying for a cloud run; the arm64 image is fine for this.
  say "local docker run of the three stages"
  local img="betterpaws-model-training:local" d="$PWD/$OUT/local"
  docker build -f src/model-training/Dockerfile --build-arg GIT_SHA="$TAG" -t "$img" .
  rm -rf "$d"; mkdir -p "$d/features" "$d/model" "$d/results"
  docker run --rm -v "$d:/out" "$img" python src/model-training/stages.py prepare --features /out/features
  docker run --rm -v "$d:/out" "$img" python src/model-training/stages.py train \
    --features /out/features --model-dir /out/model --wandb-mode disabled --run-name local
  docker run --rm -v "$d:/out" "$img" python src/model-training/stages.py evaluate \
    --features /out/features --model-dir /out/model --results-dir /out/results \
    --wandb-mode disabled --run-name local
  echo "  -> $d"
}

[ $# -eq 0 ] && usage
TAG="$(image_tag)"
for step in "$@"; do
  case "$step" in
    setup) setup ;;
    build) build ;;
    compile) compile ;;
    submit) submit ;;
    status) status ;;
    fetch) fetch ;;
    local) local_run ;;
    all) setup; build; compile; submit ;;
    *) echo "unknown step: $step" >&2; usage ;;
  esac
done
