# workflow — Vertex AI Pipelines

Two pipelines, sharing one project setup:

| | | |
|---|---|---|
| [`pipeline.py`](pipeline.py) · [`run_pipeline.sh`](run_pipeline.sh) | **scope-classifier training** | prepare-data → train-model → evaluate |
| [`rag_pipeline.py`](rag_pipeline.py) · [`run_rag_pipeline.sh`](run_rag_pipeline.sh) | **RAG data pipeline** | collect → preprocess → index → evaluate ([below](#the-rag-data-pipeline)) |

## The scope-classifier training pipeline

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
| [`RESULTS.md`](RESULTS.md) | **the one real run**: `scope-20261113-190508`, SUCCEEDED, 11 min, and what it showed |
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

**Who can run which step.**

| step | roles it needs |
|---|---|
| `setup` (once per project, idempotent) | owner, or `resourcemanager.projectIamAdmin` + `storage.admin`. It enables only the APIs that are not already on, so `serviceusage.serviceUsageAdmin` is needed only on a fresh project. It grants the Vertex service agent `artifactregistry.reader` on the repository when it may, and on the project otherwise. |
| `build` | `cloudbuild.builds.editor` **and** `serviceusage.serviceUsageConsumer` — without the second, `gcloud builds submit` fails with *forbidden from accessing the bucket `PROJECT_cloudbuild`* |
| `compile` | none |
| `submit`, `status` | `aiplatform.user` (plus `iam.serviceAccountUser` on the account, if one is passed with `--service-account`) |
| `fetch` | `storage.objectViewer` on the bucket |

**Building without Cloud Build.** On an amd64 machine (Linux, WSL, an Intel Mac) the image can be built
locally and pushed with `artifactregistry.writer` alone — the same build Cloud Build would run:

```bash
gcloud auth configure-docker us-central1-docker.pkg.dev
TAG=$(git rev-parse --short HEAD)
IMG=us-central1-docker.pkg.dev/ac215-project-509923/betterpaws/model-training:$TAG
docker build --platform linux/amd64 -f src/model-training/Dockerfile --build-arg GIT_SHA=$TAG -t $IMG .
docker push $IMG
TAG=$TAG bash src/workflow/run_pipeline.sh compile submit
```

On an arm64 laptop the same commands work under QEMU, only slower.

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
# copy each run directory whole: a `**` wildcard in `cp` flattens every file into one folder
mkdir -p /tmp/wandb-runs
for d in $(gcloud storage ls "gs://$BUCKET/pipeline-root/*/<run id>/**/run-*.wandb" | xargs -n1 dirname); do
  gcloud storage cp -r "$d" /tmp/wandb-runs/
done
cd src/model-training && uv run wandb login
uv run python wandb_sync.py --entity <entity> --project betterpaws-scope-classifier /tmp/wandb-runs/offline-run-*
```

Use `wandb_sync.py`, not the stock `wandb sync`, which reports success while uploading nothing; and do not use
`WANDB_MODE=online`, because the current W&B server breaks run creation
([FINAL_EVALUATION.md](../model-training/FINAL_EVALUATION.md#syncing-an-offline-run-and-why-wandb-sync-lies)). One W&B *group* per pipeline run, one run per
step: resuming a single run across containers would need the run directory to travel between them.

## The run that exists

[`RESULTS.md`](RESULTS.md) records run `scope-20261113-190508`, SUCCEEDED, 11 min 28 s, and the same
metrics as the laptop run to four decimal places on all three guards. Two things it showed that a local run
could not — the model is **not** bit-identical across architectures (7.7 × 10⁻⁶ on the coefficients, no
change to any metric), and embedding costs **221 ms** on the 2 vCPU a step gets rather than the 52 ms a
laptop measures, which is the number production would actually pay. Its two steps are in W&B:
[train](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/tub9nvhl) and [evaluate](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/8fpikt43).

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

## The RAG data pipeline

The retrieval half of the product, rebuilt and checked on Vertex AI: the jobs `docker compose up` runs
(`data-collector`, `kb-preprocess`, `kb-embed-load`, `retrieval-demo`, `retrieval-eval`, `scope-eval`) as four
pipeline steps. No training.

```
                 ┌─ collect ─────────── data-collector image ─┐
 sources.csv ──► │ python collect.py                          │ ──► raw/  kb/*.md, manifest.json (snapshot id)
 docs/*.md       │ front matter, ## sections, length, URLs    │
 (in the image)  └────────────────────────────────────────────┘
                 ┌─ preprocess ──────── data-processor image ─┐
                 │ python -m pipeline.chunk                   │ ──► chunks/  chunks.jsonl, manifest.json
                 │ refuses input whose snapshot id differs    │
                 └────────────────────────────────────────────┘
                 ┌─ index ───────────── data-processor image ─┐
                 │ python -m pipeline.embed_load              │ ──► vector_index/  chroma.tar.gz, vectordb.json
                 │ CHROMA_PATH: embedded Chroma, not a server │
                 └────────────────────────────────────────────┘
                 ┌─ evaluate ───────────────────── rag image ─┐
                 │ pipeline.retrieve_demo                     │ ──► results/  retrieval/{eval,scope_eval,
                 │ pipeline.eval_retrieval   4 modes x 32 qs  │              retrieval_examples}.{json,md},
                 │ pipeline.eval_scope       rule guard, 24 qs│              gate.json
                 │ gate: rerank Hit@4 >= 0.9, MRR@20 >= 0.75  │     + output parameters hit1, hit4, mrr
                 └────────────────────────────────────────────┘
```

```bash
bash src/workflow/run_rag_pipeline.sh local     # build the three images, run all four steps with docker
bash src/workflow/run_rag_pipeline.sh all       # build + push + compile + submit, waits for the run
bash src/workflow/run_rag_pipeline.sh status    # recent runs (both pipelines)
bash src/workflow/run_rag_pipeline.sh fetch     # latest run's retrieval/ and gate.json -> artifacts/workflow/rag-run/
```

Same settings as the training pipeline (`PROJECT_ID`, `REGION`, `BUCKET`, `TAG`, `RUN_NAME`, `NO_CACHE`), plus
`RAG_GATE_MODE`, `MIN_HIT4` and `MIN_MRR` for the gate. The project setup is the same too: run
`bash src/workflow/run_pipeline.sh setup` once.

**Images are built with docker and pushed, not with Cloud Build.** The `rag` and `data-processor` images
share most of their layers with the ones `src/deployment/deploy_cloudrun.sh` already pushed, so a push
uploads only the layers that changed. Pushing needs `artifactregistry.writer`.

**Design notes.**

* **The steps are the compose jobs, not a rewrite.** Each step runs its service image unchanged, with the
  same entrypoint compose uses; `rag_pipeline.py` holds only the shell that moves artifacts in and out.
  `tests/test_rag_pipeline.py` asserts each step's image and entrypoint, so the logic cannot drift into the
  pipeline definition.
* **The index travels as a file.** Compose loads a ChromaDB *server*; here `index` writes an embedded
  (`CHROMA_PATH`) Chroma database, tars it into its output artifact, and `evaluate` reads that tarball. The
  evaluation therefore scores exactly the index this run built, and nothing else can write to it in between.
  Both images pin `chromadb==0.6.3`, so the embedding model for documents and queries is the same.
* **Every step works on local disk** and copies its results out at the end. Vertex mounts artifacts through
  gcsfuse, and Chroma's SQLite files are not safe on it.
* **The gate is on the mode production serves** (`rerank`). Its defaults sit under the committed evaluation
  (Hit@4 0.969, MRR@20 0.885), so a regression in chunking, embedding or ranking fails the run while one
  question's worth of noise (1/32 = 0.031) does not. If the reranker fails to load, `eval_retrieval` drops the
  `rerank` mode and the gate fails rather than falling back to another mode.
* **It publishes nothing.** `collect` runs with `STORAGE_BACKEND=local`, and no step talks to the production
  ChromaDB service. Promoting an index to production stays a deliberate deploy (`deploy_cloudrun.sh`).
* **CPU only.** 157 chunks and 32 questions; the cross-encoder in `evaluate` is the only heavy part.

**The run that exists:** [`RAG_RESULTS.md`](RAG_RESULTS.md) — `rag-20261113-190041`, SUCCEEDED in 12 min 41 s,
gate passed, evidence in [`runs/rag-20261113-190041/`](runs/rag-20261113-190041).

Its numbers, the same as the local run of the four containers (`run_rag_pipeline.sh local`) and the committed
[`docs/sample_run_vm/retrieval/eval.md`](../../docs/sample_run_vm/retrieval/eval.md) on every mode:

| mode | Hit@1 | Hit@4 | Recall@4 | MRR@20 |
|---|---|---|---|---|
| vector | 0.781 | 0.969 | 0.891 | 0.868 |
| bm25 | 0.594 | 0.812 | 0.75 | 0.718 |
| hybrid | 0.719 | 0.906 | 0.865 | 0.808 |
| **rerank** (gated) | **0.812** | **0.969** | **0.891** | **0.885** |

KB snapshot `kb-db1ee2a637b0`, 23 documents, 157 chunks; scope guard 24/24 on its gold set.
