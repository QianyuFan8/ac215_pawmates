# The RAG data pipeline on Vertex AI: one real run

Run `rag-20261113-190041`, 13 November 2026, project `ac215-project-509923`, region `us-central1`.
**SUCCEEDED**, 12 min 41 s wall clock, CPU only. Images `data-collector`, `data-processor` and `rag`, all at
tag `af533fe` (the commit that added this pipeline).
Evidence: [`runs/rag-20261113-190041/`](runs/rag-20261113-190041) — the compiled template, the gate
decision, the full retrieval and scope evaluations, and the index manifest, downloaded from the bucket.

```bash
bash src/workflow/run_rag_pipeline.sh build push compile submit      # TAG defaults to the git commit
bash src/workflow/run_rag_pipeline.sh fetch
```

## Per step

| step | image | vCPU | duration | produced |
|---|---|---|---|---|
| `collect` | data-collector | 1 | 3 min 15 s | 23 pages validated, snapshot `kb-db1ee2a637b0`, 0 invalid |
| `preprocess` | data-processor | 1 | 3 min 15 s | 157 chunks from 23 documents, snapshot id matched |
| `index` | data-processor | 2 | 3 min 45 s | 157 vectors in `care_kb`, embedded in 21.2 s; `chroma.tar.gz` 1.0 MB |
| `evaluate` | rag | 4 | 2 min 24 s | 4 retrieval modes x 32 questions, scope guard on 24, gate passed |

Most of each step is scheduling and pulling a 0.5–1.8 GB image; the work itself is seconds, except the
cross-encoder in `evaluate`.

## Retrieval, 32 labelled questions

| mode | Hit@1 | Hit@4 | Recall@4 | MRR@20 | ms/query |
|---|---|---|---|---|---|
| vector | 0.781 | 0.969 | 0.891 | 0.868 | 79 |
| bm25 | 0.594 | 0.812 | 0.750 | 0.718 | 68 |
| hybrid | 0.719 | 0.906 | 0.865 | 0.808 | 143 |
| **rerank** (served, gated) | **0.812** | **0.969** | **0.891** | **0.885** | 1041 |

**Gate** ([`gate.json`](runs/rag-20261113-190041/gate.json)): rerank Hit@4 0.969 ≥ 0.9 and MRR@20 0.885 ≥ 0.75
→ passed. The same three numbers are the `evaluate` step's output parameters (`hit1`, `hit4`, `mrr`), visible
on the run's page in the Vertex console.

**Identical to the local runs.** Every quality number matches the docker-compose evaluation committed in
[`docs/sample_run_vm/retrieval/eval.md`](../../docs/sample_run_vm/retrieval/eval.md) and the local
`run_rag_pipeline.sh local` run, on all four modes — same KB snapshot, same 157 chunks, same chromadb and
model versions. Only latency differs, which depends on the machine.

**Scope guard** ([`scope_eval.md`](runs/rag-20261113-190041/scope_eval.md)): 24/24 on its gold set.

## What it does not show

* **Not a generalisation estimate.** 32 retrieval questions written by the team against a 23-document
  library. The gate catches a regression in the pipeline; it does not say retrieval is good on questions
  nobody wrote down.
* **Nothing was deployed.** The index is an artifact in `gs://ac215-project-509923-vertex/pipeline-root/`;
  the production ChromaDB still holds whatever `deploy_cloudrun.sh` last loaded.
