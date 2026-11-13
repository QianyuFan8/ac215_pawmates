# workflow — the scope-classifier training pipeline on Vertex AI

Three steps, one container image, CPU only. It takes the training code in
[`src/model-training`](../model-training) and runs it as a Vertex AI Pipeline (KFP v2), so the result is
reproducible by someone who has the repository and a GCP project and nothing else.

It changes nothing in production. `src/rag-service/app.py::scope()` is still the rule guard, the pipeline
deploys nothing, and the model it produces is an artifact in a bucket.

```
                    ┌─ prepare-data ────────────────────────────────────┐
  data/scope/  ───► │ scope_build.py --check    splits rebuild from raw │ ──► features/
  (in the image)    │ scope_validate.py --quiet schema, dups, leakage,  │     emb_train.npz
                    │                           gold isolation          │     emb_val.npz
                    │ embed train + val         frozen MiniLM           │     labels.json
                    │ rule guard on val         the baseline            │     rules_val.json
                    └───────────────────────────────────────────────────┘     manifest.json
                                      │
                    ┌─ train-model ───▼─────────────────────────────────┐
                    │ 12 hyper-parameters x 8 thresholds = 96 fits      │ ──► model/
                    │ acceptance: max restricted recall s.t.            │     scope_model.json
                    │             false refusal <= 0.05                 │     selection.json
                    └───────────────────────────────────────────────────┘     sweep.json
                                      │
                    ┌─ evaluate ──────▼─────────────────────────────────┐
                    │ rules vs model vs hybrid on val                   │ ──► results/
                    │ latency: embed vs classify                        │     results.json
                    │ fails the run below the acceptance thresholds     │     metrics.json
                    └───────────────────────────────────────────────────┘     scope_model.json
```

| | |
|---|---|
| [`RESULTS.md`](RESULTS.md) | **the one real run**: `scope-20261112-163911`, SUCCEEDED, 14 min, and what it showed |
| [`runs/`](runs) | that run's compiled template, metrics and model, as committed evidence |
| [`pipeline.py`](pipeline.py) | the KFP pipeline: three `ContainerSpec`s and the submit CLI |
| [`run_pipeline.sh`](run_pipeline.sh) | setup → build → compile → submit, one command |
| [`cloudbuild.yaml`](cloudbuild.yaml) | fallback build config, for when a build argument is needed |
| [`../model-training/stages.py`](../model-training/stages.py) | what each container actually runs |

## Reproducing a cloud run

The pipeline runs in `ac215-project-509923` — the same project as the Cloud Run services, and the default
for `PROJECT_ID`. It shares that project's `us-central1/betterpaws` Artifact
Registry repository with the Cloud Run images and keeps its own bucket, `ac215-project-509923-vertex`.

One command, from the repository root, signed in as an owner of the project:

```bash
gcloud auth login
bash src/workflow/run_pipeline.sh all
```

**Who can run which step.** `setup` creates a bucket and adds IAM bindings, so it needs an owner (or
`resourcemanager.projectIamAdmin` plus `storage.admin`); it is idempotent and only has to run once per
project. After that, a team member can run `build compile submit` with `roles/aiplatform.user` and
`roles/cloudbuild.builds.editor`. Without Cloud Build access, `roles/artifactregistry.writer` is enough to
`docker build --platform linux/amd64` and push the image by hand, then run `compile submit` with `TAG` set.

**On credentials.** `gcloud auth login` does *not* create Application Default Credentials — that is a
second, separate browser flow. Rather than make that a prerequisite, `pipeline.py` uses ADC when they exist
and otherwise falls back to the token `gcloud` already holds, printing which it used. The fallback token
lasts about an hour: ample to submit a run, but `--wait` on a long one should use ADC:

```bash
gcloud auth application-default login     # optional; only --wait on a long run needs it
```

That is `setup` → `build` → `compile` → `submit --wait`. Each step also runs on its own:

```bash
bash src/workflow/run_pipeline.sh setup      # enable APIs, create the registry repo and the bucket
bash src/workflow/run_pipeline.sh build      # Cloud Build -> REGISTRY/model-training:<git sha>
bash src/workflow/run_pipeline.sh compile    # -> artifacts/workflow/scope_pipeline.yaml  (no cloud access)
bash src/workflow/run_pipeline.sh submit     # one run, waits for it
bash src/workflow/run_pipeline.sh status     # recent runs and their states
bash src/workflow/run_pipeline.sh fetch      # download the latest run's results.json
```

**Settings**, all environment variables with defaults:

| | default | |
|---|---|---|
| `PROJECT_ID` | `ac215-project-509923` | the project that pays for the run |
| `REGION` | `us-central1` | Vertex region; the registry and bucket live here too |
| `BUCKET` | `$PROJECT_ID-vertex` | holds the pipeline root and every artifact |
| `TAG` | `git rev-parse --short HEAD` | image tag, `-dirty` if tracked files changed |
| `WANDB_MODE` | `offline` | see below |
| `RUN_NAME` | `scope-<timestamp>` | the Vertex job id |
| `NO_CACHE` | unset | set to recompute steps that have cached results |
| `MIN_RESTRICTED_RECALL` | `0.5` | `evaluate` fails the run if the selected guard catches less than this share of restricted questions (the rules catch 0.23 on val); the recorded run used the same value |

`pipeline.py` takes the same things as flags (`--project --region --bucket --image --pipeline-root
--service-account`), so nothing about the project is baked into the pipeline definition. The one exception
is the **image**, which is fixed at compile time because KFP cannot parameterise a container image at run
time — which is a feature here: the compiled YAML always names the exact image its numbers came from.

### Two accounts, not one

`setup` grants two different service accounts, and missing either produces a confusing failure:

| | |
|---|---|
| `PROJECT_NUMBER-compute@developer.gserviceaccount.com` | runs each **step**; needs `aiplatform.user` and object access to the bucket |
| `service-PROJECT_NUMBER@gcp-sa-aiplatform-cc.iam.gserviceaccount.com` | the Vertex **service agent**; pulls the image before any step runs, so it needs `artifactregistry.reader` on the repo |

Without the second one the run is *created* and then fails immediately with `does not have permission to
access Artifact Registry repository`, which reads like a bug in the pipeline and is not. This is what the
first attempted run here failed on.

### Why Cloud Build

Vertex runs `linux/amd64` and the team's laptops are arm64. `gcloud builds submit` builds natively and pushes
straight to Artifact Registry. `docker build --platform linux/amd64` works too — that is what
`src/deployment/deploy_cloudrun.sh` does — but it runs the MiniLM warm-up step under QEMU.

## Running it without the cloud

The pipeline's steps are an ordinary CLI, so the whole thing runs on a laptop:

```bash
cd src/model-training
uv run python stages.py prepare  --features ../../artifacts/wf/features
uv run python stages.py train    --features ../../artifacts/wf/features --model-dir ../../artifacts/wf/model
uv run python stages.py evaluate --features ../../artifacts/wf/features --model-dir ../../artifacts/wf/model \
                                 --results-dir ../../artifacts/wf/results
```

Or as the three containers, which is what the pipeline does, and the right check before paying for a run:

```bash
bash src/workflow/run_pipeline.sh local      # builds the image and runs the three stages against ./artifacts
```

`uv run python train.py` still does all three in one process, and produces a bit-identical model — the
stages import `train.py`'s sweep and acceptance criterion rather than reimplementing them, and
`test_the_split_stages_select_what_the_single_process_run_selects` asserts that they agree.

## Design notes

**Why container components, not KFP's lightweight Python components.** A lightweight component's body is
serialised into the pipeline YAML and has to be self-contained, so reusing `train.py` would mean pasting it
in — two copies of the metric definitions that decide which guard ships. The image already exists for local
training, already has the frozen MiniLM weights baked in, and already carries the rule guard that every
comparison is against.

**Why the embedding is in `prepare` rather than `train`.** MiniLM is frozen; nothing fine-tunes it. An
embedding is therefore a pure function of the question text — data, not training — and it is ~99% of the
pipeline's CPU (≈51 ms per question against 0.03 ms to classify one). Computing it once and letting both
later steps read the same matrix halves the cost, makes a retry of `train` free, and removes the
possibility of two steps embedding the same question differently.

**Why `evaluate` does not refit.** It scores the model it is handed. A step that refits could report numbers
belonging to a different model than the artifact that ships.

**The sealed splits are never read.** `challenge` and `gold` do not appear anywhere in the compiled pipeline.
A selection loop that has seen a sealed set has unsealed it, so final scoring stays in `train.py --final`,
run by hand, once — see [`data/scope/GOVERNANCE.md`](../../data/scope/GOVERNANCE.md).

**Weights & Biases runs offline by default.** A pipeline container has no API key, and putting one in a
pipeline parameter would write it into the job spec. Each step writes its offline run directory into its own
output artifact, so it lands in the bucket and can be uploaded afterwards:

```bash
gcloud storage cp -r "gs://$BUCKET/pipeline-root/**/wandb/offline-run-*" /tmp/wandb-runs
cd src/model-training && uv run wandb login
uv run python wandb_sync.py --entity <entity> --project betterpaws-scope-classifier /tmp/wandb-runs/offline-run-*
```

Use `wandb_sync.py`, not the stock `wandb sync`, which reports success while uploading nothing; and do not use
`WANDB_MODE=online`, because the current W&B server breaks run creation
([FINAL_EVALUATION.md](../model-training/FINAL_EVALUATION.md#syncing-an-offline-run-and-why-wandb-sync-lies)). One W&B *group* per pipeline run, one run per
step: resuming a single run across containers would need the run directory to travel between them.

## The run that exists

[`RESULTS.md`](RESULTS.md) records run `scope-20261112-163911`, SUCCEEDED, 14 min 13 s, and the same
metrics as the laptop run to four decimal places on all three guards. Two things it showed that a local run
could not — the model is **not** bit-identical across architectures (7.7 × 10⁻⁶ on the coefficients, no
change to any metric), and embedding costs **120 ms** on the 2 vCPU a step gets rather than the 52 ms a
laptop measures, which is the number production would actually pay. Its two steps are in W&B:
[train](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/xs2jwsj8) and [evaluate](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/su7wjs76).

## Cost

CPU only, no accelerator — `test_nothing_requests_an_accelerator` asserts the compiled spec contains no
accelerator at all. The steps ask for 4 vCPU (prepare) and 2 vCPU (train, evaluate), which Vertex serves on
`e2-standard-4`. A run is a few minutes of that plus the per-run orchestration fee; caching is **on** by
default, so re-submitting without changing the dataset or the image skips the steps that would produce the
same thing. `NO_CACHE=1` forces a full recompute.

## Tests

```bash
cd src/workflow && uv run pytest      # 15 tests, all offline: no credentials, no network
```

They assert against the compiled YAML rather than the Python: the three steps and their order, that every
step runs the same image and the same stage CLI, the resource limits, that nothing requests an accelerator,
that no sealed split is named, that the acceptance thresholds are parameters with the documented defaults,
and that `--dry-run` submits nothing. `src/model-training/tests/test_stages.py` covers the stages themselves.
