"""The RAG data pipeline, for Vertex AI Pipelines (KFP v2): preprocessing, indexing, retrieval evaluation.

    uv run python rag_pipeline.py compile --registry REG --tag TAG [--out rag_pipeline.yaml]
    uv run python rag_pipeline.py run     --project P --region R --bucket B --registry REG --tag TAG
    uv run python rag_pipeline.py run     ... --dry-run        print the job spec, submit nothing

Four steps. Each one runs an image the docker-compose pipeline already runs, with the same entrypoint:

    collect     data-collector   python collect.py               validate sources.csv + the curated pages,
                                                                 fix the raw snapshot id
    preprocess  data-processor   python -m pipeline.chunk        section-aware chunks, checked against the
                                                                 collector's snapshot id
    index       data-processor   python -m pipeline.embed_load   MiniLM embeddings into a Chroma collection,
                                                                 shipped as an artifact (chroma.tar.gz)
    evaluate    rag              python -m pipeline.retrieve_demo / eval_retrieval / eval_scope
                                                                 vector | bm25 | hybrid | rerank on the
                                                                 labelled questions; fails the run below
                                                                 the retrieval gate

No RAG logic lives in this file - only the plumbing between steps. What changes between compose and Vertex
is where the vector store lives: compose loads a ChromaDB *server*; here `index` writes an embedded
(`CHROMA_PATH`) Chroma database and hands it to `evaluate` as a file, so evaluation scores exactly the index
this run built and nothing else can write to it. Same chromadb version (0.6.3) in both images.

Every step works in a local directory and copies its results to the output artifact at the end: Chroma
keeps SQLite files, and SQLite on the gcsfuse mount Vertex gives artifacts is not safe.

The pipeline does not publish anything: the production ChromaDB and bucket are untouched, and the index is
an artifact in the pipeline root.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

import yaml
from kfp import compiler, dsl

from pipeline import SUCCEEDED, TERMINAL, credentials, state_label, state_name

PIPELINE_NAME = "betterpaws-rag-data"
DEFAULT_REGION = "us-central1"
# The gate is on the mode the rag API serves (rerank). Defaults sit under the committed evaluation
# (Hit@4 0.969, MRR@20 0.885 on 32 questions), so a regression in chunking, embedding or ranking fails the
# run while one question's worth of noise (1/32 = 0.031) does not.
GATE_MODE, MIN_HIT4, MIN_MRR = "rerank", 0.9, 0.75
MODES = ["vector", "bm25", "hybrid", "rerank"]
IMAGES = {"collect": "data-collector", "preprocess": "data-processor", "index": "data-processor",
          "evaluate": "rag"}
RESOURCES = {
    "collect": {"cpu": "1", "memory": "2G"},
    "preprocess": {"cpu": "1", "memory": "2G"},
    "index": {"cpu": "2", "memory": "4G"},        # MiniLM over ~160 chunks
    "evaluate": {"cpu": "4", "memory": "8G"},     # four modes x 32 questions; the cross-encoder dominates
}

# --- the shell around each entrypoint. $0, $1 ... are the KFP placeholders passed as args.
SH_COLLECT = """set -eu
mkdir -p "$0"
python collect.py
cp -r /artifacts/raw /artifacts/logs "$0"/
"""
SH_PREPROCESS = """set -eu
mkdir -p "$1"
mkdir -p /artifacts && cp -r "$0"/raw /artifacts/
KB_DIR=/artifacts/raw/kb python -m pipeline.chunk
cp -r /artifacts/kb /artifacts/logs "$1"/
"""
SH_INDEX = """set -eu
mkdir -p "$1"
mkdir -p /artifacts && cp -r "$0"/kb /artifacts/
ANONYMIZED_TELEMETRY=False CHROMA_PATH=/tmp/chroma CHROMA_URL=embedded python -m pipeline.embed_load
tar -czf "$1"/chroma.tar.gz -C /tmp chroma
cp /artifacts/kb/vectordb.json "$1"/
cp -r /artifacts/logs "$1"/
"""
SH_EVALUATE = """set -eu
mkdir -p "$1"
mkdir -p /tmp/chroma-root && tar -xzf "$0"/chroma.tar.gz -C /tmp/chroma-root
export CHROMA_PATH=/tmp/chroma-root/chroma CHROMA_URL=embedded ANONYMIZED_TELEMETRY=False
python -m pipeline.retrieve_demo
python -m pipeline.eval_retrieval
python -m pipeline.eval_scope
cp -r /artifacts/retrieval /artifacts/logs "$1"/
python - "$1" "$2" "$3" "$4" "$5" "$6" "$7" <<'EOF'
import json, sys
results, gate_mode, min_hit4, min_mrr, hit1_out, hit4_out, mrr_out = sys.argv[1:]
ev = json.load(open(results + "/retrieval/eval.json"))
if gate_mode not in ev["summary"]:   # eval_retrieval drops rerank when the reranker fails to load
    sys.exit(f"retrieval gate: mode {gate_mode} was not evaluated ({sorted(ev['summary'])})")
mode = gate_mode
s = ev["summary"][mode]["all"]
for path, key in ((hit1_out, "hit1"), (hit4_out, "hit4"), (mrr_out, "mrr")):
    open(path, "w").write(str(s[key]))
gate = {"mode": mode, "hit4": s["hit4"], "min_hit4": float(min_hit4), "mrr": s["mrr"], "min_mrr": float(min_mrr)}
gate["passed"] = s["hit4"] >= float(min_hit4) and s["mrr"] >= float(min_mrr)
json.dump(gate, open(results + "/gate.json", "w"), indent=2)
print("retrieval gate", json.dumps(gate))
sys.exit(0 if gate["passed"] else 1)
EOF
"""


def images_for(registry: str, tag: str) -> dict:
    return {step: f"{registry}/{name}:{tag}" for step, name in IMAGES.items()}


def build_components(images: dict):
    """Images are baked in at compile time - KFP cannot parameterise them at run time - so the compiled
    YAML names the exact images, and therefore the exact knowledge base and gold set, a run used."""

    @dsl.container_component
    def collect(raw: dsl.Output[dsl.Dataset]):
        """sources.csv and the curated pages are baked into the data-collector image."""
        return dsl.ContainerSpec(image=images["collect"], command=["sh", "-c"], args=[SH_COLLECT, raw.path])

    @dsl.container_component
    def preprocess(raw: dsl.Input[dsl.Dataset], chunks: dsl.Output[dsl.Dataset]):
        return dsl.ContainerSpec(image=images["preprocess"], command=["sh", "-c"],
                                 args=[SH_PREPROCESS, raw.path, chunks.path])

    @dsl.container_component
    def index(chunks: dsl.Input[dsl.Dataset], vector_index: dsl.Output[dsl.Artifact]):
        return dsl.ContainerSpec(image=images["index"], command=["sh", "-c"],
                                 args=[SH_INDEX, chunks.path, vector_index.path])

    @dsl.container_component
    def evaluate(vector_index: dsl.Input[dsl.Artifact], results: dsl.Output[dsl.Dataset],
                 gate_mode: str, min_hit4: float, min_mrr: float,
                 hit1: dsl.OutputPath(float), hit4: dsl.OutputPath(float), mrr: dsl.OutputPath(float)):
        """Scores the index it is handed. Exits non-zero if `gate_mode` misses the retrieval gate."""
        return dsl.ContainerSpec(image=images["evaluate"], command=["sh", "-c"],
                                 args=[SH_EVALUATE, vector_index.path, results.path, gate_mode, min_hit4,
                                       min_mrr, hit1, hit4, mrr])

    return collect, preprocess, index, evaluate


def build_pipeline(images: dict):
    collect, preprocess, index, evaluate = build_components(images)

    @dsl.pipeline(name=PIPELINE_NAME,
                  description="Collect and validate the care library, chunk it, embed it into a Chroma index, "
                              "and evaluate retrieval on the labelled questions. CPU only; publishes nothing.")
    def pipe(gate_mode: str = GATE_MODE, min_hit4: float = MIN_HIT4, min_mrr: float = MIN_MRR):
        c = collect().set_display_name("collect")
        p = preprocess(raw=c.outputs["raw"]).set_display_name("preprocess")
        i = index(chunks=p.outputs["chunks"]).set_display_name("index")
        e = evaluate(vector_index=i.outputs["vector_index"], gate_mode=gate_mode, min_hit4=min_hit4,
                     min_mrr=min_mrr).set_display_name("evaluate")
        for task, name in ((c, "collect"), (p, "preprocess"), (i, "index"), (e, "evaluate")):
            r = RESOURCES[name]
            task.set_cpu_limit(r["cpu"]).set_memory_limit(r["memory"])
            task.set_retry(num_retries=1)

    return pipe


# ---------------------------------------------------------------- CLI
def do_compile(a) -> int:
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    compiler.Compiler().compile(build_pipeline(images_for(a.registry, a.tag)), str(out))
    spec = yaml.safe_load(out.read_text())
    images = sorted({e["container"]["image"] for e in spec["deploymentSpec"]["executors"].values()})
    print(f"  compiled {out}  ({out.stat().st_size // 1024} KB)")
    print(f"  components: {', '.join(sorted(spec['components']))}")
    print("  images:     " + "\n              ".join(images))
    return 0


def do_run(a) -> int:
    from google.cloud import aiplatform

    run_name = a.run_name or f"rag-{time.strftime('%Y%m%d-%H%M%S')}"
    template = Path(a.out)
    template.parent.mkdir(parents=True, exist_ok=True)
    compiler.Compiler().compile(build_pipeline(images_for(a.registry, a.tag)), str(template))
    pipeline_root = a.pipeline_root or f"gs://{a.bucket}/pipeline-root"
    params = {"gate_mode": a.gate_mode, "min_hit4": a.min_hit4, "min_mrr": a.min_mrr}

    print(f"  project        {a.project}\n  region         {a.region}\n  pipeline_root  {pipeline_root}")
    print(f"  images         {a.registry}/{{data-collector,data-processor,rag}}:{a.tag}")
    print(f"  job id         {run_name}\n  caching        {not a.no_cache}\n  parameters     {json.dumps(params)}")
    if a.dry_run:
        print("  --dry-run: compiled only, nothing submitted")
        return 0

    creds, how = credentials()
    print(f"  credentials    {how}")
    aiplatform.init(project=a.project, location=a.region, staging_bucket=f"gs://{a.bucket}", credentials=creds)
    job = aiplatform.PipelineJob(display_name=PIPELINE_NAME, template_path=str(template),
                                 pipeline_root=pipeline_root, parameter_values=params, job_id=run_name,
                                 enable_caching=not a.no_cache, project=a.project, location=a.region,
                                 credentials=creds)
    job.submit(service_account=a.service_account or None)
    print(f"\n  submitted: {job.resource_name}")
    print(f"  console:   https://console.cloud.google.com/vertex-ai/locations/{a.region}/pipelines/runs/"
          f"{run_name}?project={a.project}")
    if a.wait:
        job.wait()
        print(f"  final state: {state_label(job.state)}")
        name = state_name(job.state)
        if name == SUCCEEDED:
            return 0
        if name not in TERMINAL:
            print(f"  the run has not finished: {state_label(job.state)}")
        return 1
    return 0


def do_local(a) -> int:
    """The four steps as plain `docker run`s of the same images and the same shell, one directory per
    artifact under --workdir. The check to run before paying for a cloud run."""
    import subprocess
    w = Path(a.workdir).resolve()
    dirs = {k: w / k for k in ("raw", "chunks", "vector_index", "results", "params")}
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    io = lambda k: f"/io/{k}"                                  # noqa: E731
    imgs = images_for(a.registry, a.tag)
    steps = [
        ("collect", SH_COLLECT, [io("raw")]),
        ("preprocess", SH_PREPROCESS, [io("raw"), io("chunks")]),
        ("index", SH_INDEX, [io("chunks"), io("vector_index")]),
        ("evaluate", SH_EVALUATE, [io("vector_index"), io("results"), a.gate_mode, str(a.min_hit4),
                                   str(a.min_mrr), io("params/hit1"), io("params/hit4"), io("params/mrr")]),
    ]
    rc = 0
    for name, script, args in steps:
        print(f"\n== {name}  ({imgs[name]})", flush=True)
        r = subprocess.run(["docker", "run", "--rm", "-v", f"{w}:/io", imgs[name], "sh", "-c", script, *args])
        if r.returncode:
            print(f"  {name} failed (exit {r.returncode})")
            rc = r.returncode
            break
    # the containers run as root; hand the outputs back so the next run (or `rm`) does not need sudo
    subprocess.run(["docker", "run", "--rm", "-v", f"{w}:/io", imgs["collect"],
                    "chown", "-R", f"{os.getuid()}:{os.getgid()}", "/io"])
    if not rc:
        print(f"\n  -> {w}")
    return rc


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--registry", default=os.getenv("REGISTRY"), required=not os.getenv("REGISTRY"),
                       help="e.g. us-central1-docker.pkg.dev/PROJECT/betterpaws")
        p.add_argument("--tag", default=os.getenv("TAG"), required=not os.getenv("TAG"),
                       help="image tag shared by data-collector, data-processor and rag (the git commit)")
        p.add_argument("--out", default="rag_pipeline.yaml")

    def gate(p):
        p.add_argument("--gate-mode", default=os.getenv("RAG_GATE_MODE", GATE_MODE), choices=MODES)
        p.add_argument("--min-hit4", type=float, default=float(os.getenv("MIN_HIT4", MIN_HIT4)))
        p.add_argument("--min-mrr", type=float, default=float(os.getenv("MIN_MRR", MIN_MRR)))

    c = sub.add_parser("compile", help="compile the pipeline to YAML; no cloud access needed")
    common(c)
    c.set_defaults(fn=do_compile)

    r = sub.add_parser("run", help="compile and submit one run to Vertex AI Pipelines")
    common(r)
    r.add_argument("--project", default=os.getenv("GCP_PROJECT"), required=not os.getenv("GCP_PROJECT"))
    r.add_argument("--region", default=os.getenv("GCP_REGION", DEFAULT_REGION))
    r.add_argument("--bucket", default=os.getenv("GCS_BUCKET"), required=not os.getenv("GCS_BUCKET"),
                   help="bucket name without gs://; holds the pipeline root and every artifact")
    r.add_argument("--pipeline-root", default=os.getenv("PIPELINE_ROOT"))
    r.add_argument("--service-account", default=os.getenv("PIPELINE_SERVICE_ACCOUNT"))
    r.add_argument("--run-name", default=None, help="job id; default rag-YYYYmmdd-HHMMSS")
    gate(r)
    r.add_argument("--no-cache", action="store_true")
    r.add_argument("--wait", action="store_true")
    r.add_argument("--dry-run", action="store_true")
    r.set_defaults(fn=do_run)

    lo = sub.add_parser("local", help="run the four steps with docker on this machine")
    common(lo)
    lo.add_argument("--workdir", default="../../artifacts/workflow/rag-local")
    gate(lo)
    lo.set_defaults(fn=do_local)
    return ap


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
