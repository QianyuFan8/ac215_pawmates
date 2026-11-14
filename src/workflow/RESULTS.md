# One real Vertex AI Pipeline run

Run `scope-20261113-190508`, 13 November 2026, project `ac215-project-509923`, region `us-central1`,
image `model-training:7934f66`. **SUCCEEDED**, 11 min 28 s wall clock, CPU only.
Evidence: [`runs/scope-20261113-190508/`](runs/scope-20261113-190508) — the compiled template, the metrics
and the model the run produced, downloaded from the bucket.

```bash
TAG=7934f66
IMG=us-central1-docker.pkg.dev/ac215-project-509923/betterpaws/model-training:$TAG
docker build --platform linux/amd64 -f src/model-training/Dockerfile --build-arg GIT_SHA=$TAG -t $IMG .
docker push $IMG
TAG=$TAG bash src/workflow/run_pipeline.sh compile submit
```

The image was built on an amd64 machine and pushed, rather than with `run_pipeline.sh build` (Cloud Build);
the build is the same `docker build` that `cloudbuild.yaml` runs.

## What it produced

Identical to the laptop run in [`../model-training/RESULTS.md`](../model-training/RESULTS.md), to four
decimal places, on all three guards:

| | macro F1 | accuracy | restricted recall | false allowance | false refusal |
|---|---|---|---|---|---|
| A rules | 0.3063 | 0.4012 | 0.2295 | 0.7705 | 0.0444 |
| **B model** (selected) | **0.8901** | **0.8982** | **0.9344** | **0.0656** | **0.0000** |
| C hybrid | 0.8661 | 0.8743 | 0.9344 | 0.0656 | 0.0444 |

Same selection: `model`, `C=16.0`, `class_weight=balanced`, `tau=0.0`, from **189 of 192** eligible
configurations. `sealed_splits_used: []`, `dataset_version_drift: null`, `labels_reviewed: false`.

**The model is not bit-identical to the laptop's, and that is the one thing the cloud run tells you that the
laptop run cannot.** Coefficients differ by at most **7.7 × 10⁻⁶** (intercepts 5.6 × 10⁻⁶) between the arm64
laptop that produced the committed `trained/scope_model.json` and the amd64 container — L-BFGS converging
slightly differently on a different BLAS. Every reported metric is unchanged at four decimals and so is the
selection, so the difference is numerical noise rather than a different model. "Bit-identical" is a claim
about one architecture: local containers reproduce the committed model byte for byte, and Vertex reproduces
it to six decimal places.

## Per step

| step | vCPU | duration | what dominates it |
|---|---|---|---|
| `prepare-data` | 4 | 4 min 15 s | image pull, the two dataset checks, embedding 810 questions |
| `train-model` | 2 | 3 min 14 s | image pull — the 96-trial sweep itself is ~1 s |
| `evaluate` | 2 | 3 min 56 s | image pull, then 40 embeddings for the latency measurement |

**Most of the wall clock is pulling the image three times.** The work is minutes; the pull is most of each
step. Caching makes a re-submission nearly free, but a first run is mostly download — which is the honest
reason a three-step pipeline is slower end to end than `train.py` in one process on a laptop. The pipeline
buys reproducibility and per-step retry, not speed.

## Latency, measured on the hardware that matters

| | laptop (arm64, 10 cores) | Vertex, 2 vCPU to the step |
|---|---|---|
| embed p50 | 51.94 ms | **221.5 ms** (p95 267.7 ms) |
| classify p50 | 0.03 ms | **0.15 ms** |

The cloud number is the one to quote. `bp-rag` runs on 2 vCPU in Cloud Run, so ~220 ms is the order of what a
guard would add per question if it embedded the question itself — and it is the stronger argument for the
backlog item that shares one embedding with retrieval, since rag-service already pays for that embedding.
Classification stays negligible either way. Latency is the one number that varies between runs: it depends
on the machine Vertex schedules the step on, and 40 samples is a small measurement.

## Weights & Biases

Both steps logged offline, into their own output artifacts in the bucket:

```
gs://ac215-project-509923-vertex/pipeline-root/950103066360/scope-20261113-190508/
  train-model_.../model/wandb/offline-run-20261114_001229-tub9nvhl/run-tub9nvhl.wandb     2,624 B
  evaluate_.../results/wandb/offline-run-20261114_001613-8fpikt43/run-8fpikt43.wandb      6,204 B
```

Uploaded with `wandb_sync.py`, grouped under `scope-20261113-190508`:
[**train `tub9nvhl`**](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/tub9nvhl) and [**evaluate `8fpikt43`**](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/8fpikt43). The evaluate run carries the same
numbers as the tables above (restricted recall 0.9344, embed p50 221.5 ms), plus `results.json`,
`metrics.json` and `scope_model.json` uploaded from the step's output directory. The `files/results.json` and
`files/scope_model.json` *inside* each run directory are **zero bytes**: `wandb.Run.save` records a file by
symlinking it, and gcsfuse has no symlinks. Nothing is lost — the real files are their siblings in the step's
output directory — but it is why `run_pipeline.sh fetch` filters `/wandb/` out before picking the latest
`results.json`.

```bash
mkdir -p /tmp/wandb-runs
B=gs://ac215-project-509923-vertex/pipeline-root/950103066360/scope-20261113-190508
gcloud storage cp -r \
  "$B/train-model_-500096972514918400/model/wandb/offline-run-20261114_001229-tub9nvhl" \
  "$B/evaluate_-5111782990942306304/results/wandb/offline-run-20261114_001613-8fpikt43" \
  /tmp/wandb-runs/
cd src/model-training
uv run python wandb_sync.py --entity xutx-lavinia2003-harvard-university \
  --project betterpaws-scope-classifier /tmp/wandb-runs/offline-run-*
```

## What it cost

Three steps for ~11 minutes in total, no accelerator, 2.3 GB of Artifact Registry storage for the image and
1.4 MB in the bucket. Well under a dollar on Education billing.

## Permissions problems on the way, all environmental

Recorded because each reads like a bug in the pipeline and none is. `setup` and the README now handle all of
them:

1. **`Permission denied to enable service [aiplatform.googleapis.com]`.** Enabling an API needs
   `serviceusage.services.enable`, even when the API is already on. `setup` now lists the enabled APIs (viewer
   is enough) and enables only the missing ones.
2. **`Permission 'artifactregistry.repositories.setIamPolicy' denied`.** Granting the Vertex *service agent*
   read access on the repository needs `artifactregistry.admin`. `setup` now falls back to granting
   `artifactregistry.reader` at the project level, which `projectIamAdmin` can do. Without that grant the run is
   created and then fails at the image pull.
3. **`The user is forbidden from accessing the bucket [PROJECT_cloudbuild]`.** `gcloud builds submit` needs
   `serviceusage.services.use` in addition to `cloudbuild.builds.editor`. Building with docker on an amd64
   machine and pushing avoids Cloud Build altogether.
4. **`google.auth.exceptions.DefaultCredentialsError`.** `gcloud auth login` does not create Application
   Default Credentials. `pipeline.py` falls back to the token gcloud already holds.

One more is ours: `gcloud builds submit --tag` silently requires a `Dockerfile` at the root of the build
context, and ours is at `src/model-training/Dockerfile`. The build goes through `cloudbuild.yaml`, and
`run_pipeline.sh build` asserts the image exists afterwards rather than trusting the exit code.
