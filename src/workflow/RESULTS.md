# One real Vertex AI Pipeline run

Run `scope-20261112-163911`, 12 November 2026, project `ac-215-project-507518`, region `us-central1`,
image `model-training:d5bc0ec`. **SUCCEEDED**, 14 min 13 s wall clock, CPU only.
Evidence: [`runs/scope-20261112-163911/`](runs/scope-20261112-163911) — the compiled template, the metrics
and the model the run produced, downloaded from the bucket.

```bash
gcloud builds submit --config=src/workflow/cloudbuild.yaml --timeout=30m \
  --substitutions=_IMAGE=us-central1-docker.pkg.dev/ac-215-project-507518/betterpaws/model-training:d5bc0ec,_GIT_SHA=d5bc0ec
cd src/workflow && uv run python pipeline.py run \
  --project ac-215-project-507518 --region us-central1 --bucket ac-215-project-507518-vertex \
  --image us-central1-docker.pkg.dev/ac-215-project-507518/betterpaws/model-training:d5bc0ec \
  --wandb-mode offline --min-restricted-recall 0.5 --wait
```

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

**The model is not bit-identical, and that is the one thing the cloud run tells you that the laptop run
cannot.** Coefficients differ by at most **7.7 × 10⁻⁶** between the arm64 laptop and the amd64 container —
L-BFGS converging slightly differently on a different BLAS. Every reported metric is unchanged at four
decimals and so is the selection, so the difference is numerical noise rather than a different model. But
it means "bit-identical" is a claim about one architecture: three *local* containers reproduce the
committed `trained/scope_model.json` byte for byte, and Vertex reproduces it to six decimal places.

## Per step

| step | vCPU | duration | what dominates it |
|---|---|---|---|
| `prepare-data` | 4 | 6 min 29 s | image pull, the two dataset checks, embedding 810 questions |
| `train-model` | 2 | 3 min 45 s | image pull — the 96-trial sweep itself is ~1 s |
| `evaluate` | 2 | 3 min 56 s | image pull, then 40 embeddings for the latency measurement |

**Most of the wall clock is pulling a 1.6 GB image three times.** The work is minutes; the pull is most of
each step. Caching makes a re-submission nearly free, but a first run is mostly download — which is the
honest reason a three-step pipeline is slower end to end than `train.py` in one process on a laptop. The
pipeline buys reproducibility and per-step retry, not speed.

## Latency, measured on the hardware that matters

| | laptop (arm64, 10 cores) | Vertex `e2-standard-4`, 2 vCPU to the step |
|---|---|---|
| embed p50 | 51.94 ms | **120.03 ms** |
| classify p50 | 0.03 ms | **0.11 ms** |

The cloud number is the one to quote. `bp-rag` runs on 2 vCPU in Cloud Run, so ~120 ms is what a guard
would actually add per question if it embedded the question itself — and it is the stronger argument for
the backlog item that shares one embedding with retrieval, since rag-service already pays that 120 ms.
Classification stays negligible either way.

## Weights & Biases

Both steps logged offline, into their own output artifacts in the bucket:

```
.../train-model_.../model/wandb/offline-run-20261112_214917-xs2jwsj8/run-xs2jwsj8.wandb     2,594 B
.../evaluate_.../results/wandb/offline-run-20261112_215312-su7wjs76/run-su7wjs76.wandb      6,170 B
```

Both have since been uploaded with `wandb_sync.py` and are grouped under `scope-20261112-163911`:
[**train `xs2jwsj8`**](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/xs2jwsj8) and [**evaluate `su7wjs76`**](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/su7wjs76). The evaluate run carries the same
numbers as the table above (restricted recall 0.9344, embed p50 120.03 ms), plus `results.json`,
`metrics.json` and `scope_model.json` uploaded from the step's output directory. The `files/results.json` and `files/scope_model.json` *inside* each run
directory are **zero bytes**: `wandb.Run.save` records a file by symlinking it, and gcsfuse has no
symlinks. Nothing is lost — the real files are their siblings in the step's output directory — but it is
why `run_pipeline.sh fetch` filters `/wandb/` out before picking the latest `results.json`.

## What it cost

Three steps on `e2-standard-4` for ~14 minutes in total, no accelerator, plus one Cloud Build (2 min 8 s on
`e2-highcpu-8`), 1.6 GB of Artifact Registry storage and ~90 MB in the bucket. Well under a dollar on
Education billing.

## Two failures on the way, both environmental

Recorded because both read like a bug in the pipeline and neither is:

1. **`google.auth.exceptions.DefaultCredentialsError`.** `gcloud auth login` does not create Application
   Default Credentials. `pipeline.py` now falls back to the token gcloud already holds.
2. **`Vertex AI Service Agent ... does not have permission to access Artifact Registry repository`.** Vertex
   pulls the image with its *service agent*, a different account from the one the steps run as. `setup`
   now grants both; the README has the table.

A third was ours: `gcloud builds submit --tag` silently requires a `Dockerfile` at the root of the build
context, and ours is at `src/model-training/Dockerfile`, so two builds failed with
`Dockerfile required when specifying --tag` and the registry stayed empty while the pipeline reported
`The image ... does not exist`. The build now goes through `cloudbuild.yaml`, and `run_pipeline.sh build`
asserts the image exists afterwards rather than trusting the exit code.
