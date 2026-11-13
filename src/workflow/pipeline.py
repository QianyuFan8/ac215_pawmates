"""The scope-classifier training pipeline, for Vertex AI Pipelines (KFP v2).

    uv run python pipeline.py compile --image IMAGE [--out scope_pipeline.yaml]
    uv run python pipeline.py run     --project P --region R --bucket B --image IMAGE
    uv run python pipeline.py run     ... --dry-run        print the job spec, submit nothing

Three steps, each one container of the `model-training` image running `src/model-training/stages.py`:

    prepare-data  -> features/   validate the dataset, preserve the committed splits, embed train and val
    train-model   -> model/      sweep, apply the acceptance criterion, write scope_model.json
    evaluate      -> results/    rules vs model vs hybrid on val, metrics and the model artifact

No training logic lives in this file. Each step is a thin `ContainerSpec` around the same CLI that runs
locally, so what the cloud executes and what a laptop executes are the same code path - which is the only
version of "reproducible" worth claiming.

Why container components rather than KFP's lightweight Python components: a lightweight component's body is
serialised into the pipeline YAML and must be self-contained, so reusing train.py would mean copying it in.
The image already exists for local training, already has the frozen MiniLM weights baked in, and already
carries the rule guard that is the comparison baseline.

CPU only. Nothing here requests an accelerator, and the default machine is the smallest that fits.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import yaml
from kfp import compiler, dsl

PIPELINE_NAME = "betterpaws-scope-classifier"
STAGES = "src/model-training/stages.py"

# Deliberately modest: the whole pipeline is 12 logistic regressions over a 643 x 384 matrix and ~810
# sentence embeddings. `prepare` gets the cores because embedding is the only part that uses them.
RESOURCES = {
    "prepare-data": {"cpu": "4", "memory": "8G"},
    "train-model": {"cpu": "2", "memory": "4G"},
    "evaluate": {"cpu": "2", "memory": "4G"},
}
DEFAULT_REGION = "us-central1"


def build_components(image: str):
    """The three steps. `image` is baked in at compile time - KFP cannot parameterise a container image at
    run time - so the compiled YAML always names the exact image its numbers came from."""

    @dsl.container_component
    def prepare_data(features: dsl.Output[dsl.Dataset]):
        """Gate on the dataset's own checks, then embed. Fails the pipeline before any compute is spent on
        a dataset that does not rebuild or does not validate."""
        return dsl.ContainerSpec(
            image=image,
            command=["python", STAGES],
            args=["prepare", "--features", features.path],
        )

    @dsl.container_component
    def train_model(features: dsl.Input[dsl.Dataset], model: dsl.Output[dsl.Model],
                    run_name: str, wandb_project: str, wandb_mode: str,
                    max_false_refusal: float, taus: str,
                    selected_strategy: dsl.OutputPath(str)):
        return dsl.ContainerSpec(
            image=image,
            command=["python", STAGES],
            args=["train", "--features", features.path, "--model-dir", model.path,
                  "--max-false-refusal", max_false_refusal, "--taus", taus,
                  "--run-name", run_name, "--wandb-project", wandb_project,
                  "--wandb-mode", wandb_mode, "--wandb-dir", model.path,
                  "--selected-strategy-out", selected_strategy],
        )

    @dsl.container_component
    def evaluate(features: dsl.Input[dsl.Dataset], model: dsl.Input[dsl.Model],
                 results: dsl.Output[dsl.Dataset],
                 run_name: str, wandb_project: str, wandb_mode: str,
                 max_false_refusal: float, min_restricted_recall: float, latency_n: int,
                 restricted_recall: dsl.OutputPath(float), false_refusal: dsl.OutputPath(float),
                 macro_f1: dsl.OutputPath(float), strategy: dsl.OutputPath(str)):
        """Scores the model it is handed; never refits, so the reported numbers belong to the artifact that
        ships. Exits non-zero if the selected guard misses the acceptance thresholds."""
        return dsl.ContainerSpec(
            image=image,
            command=["python", STAGES],
            args=["evaluate", "--features", features.path, "--model-dir", model.path,
                  "--results-dir", results.path, "--latency-n", latency_n,
                  "--max-false-refusal", max_false_refusal,
                  "--min-restricted-recall", min_restricted_recall,
                  "--run-name", run_name, "--wandb-project", wandb_project,
                  "--wandb-mode", wandb_mode, "--wandb-dir", results.path,
                  "--restricted-recall-out", restricted_recall,
                  "--false-refusal-out", false_refusal, "--macro-f1-out", macro_f1,
                  "--strategy-out", strategy],
        )

    return prepare_data, train_model, evaluate


def build_pipeline(image: str):
    prepare_data, train_model, evaluate = build_components(image)

    @dsl.pipeline(name=PIPELINE_NAME,
                  description="Validate the scope dataset, train the linear scope classifier, and compare "
                              "it with the rule guard on val. CPU only. Sealed splits are never read.")
    def pipe(run_name: str = "manual",
             wandb_project: str = "betterpaws-scope-classifier",
             wandb_mode: str = "offline",
             max_false_refusal: float = 0.05,
             min_restricted_recall: float = 0.5,
             taus: str = "0.0,0.3,0.4,0.5,0.6,0.7,0.8,0.9",
             latency_n: int = 40):
        prep = prepare_data().set_display_name("prepare-data")
        tr = train_model(features=prep.outputs["features"], run_name=run_name,
                         wandb_project=wandb_project, wandb_mode=wandb_mode,
                         max_false_refusal=max_false_refusal, taus=taus).set_display_name("train-model")
        ev = evaluate(features=prep.outputs["features"], model=tr.outputs["model"], run_name=run_name,
                      wandb_project=wandb_project, wandb_mode=wandb_mode,
                      max_false_refusal=max_false_refusal,
                      min_restricted_recall=min_restricted_recall,
                      latency_n=latency_n).set_display_name("evaluate")
        for task, name in ((prep, "prepare-data"), (tr, "train-model"), (ev, "evaluate")):
            r = RESOURCES[name]
            task.set_cpu_limit(r["cpu"]).set_memory_limit(r["memory"])
            task.set_retry(num_retries=1)      # one retry absorbs a transient image pull or node preemption

    return pipe


# ---------------------------------------------------------------- credentials
# ---------------------------------------------------------------- pipeline state
# `PipelineState` is an IntEnum, and Python 3.11 changed IntEnum.__str__ to int.__str__, so
# str(job.state) is "4", not "PipelineState.PIPELINE_STATE_SUCCEEDED". The original check was
# `"SUCCEEDED" in str(job.state)`, which is therefore False for a run that succeeded: `run --wait` exited 1
# on every successful pipeline, and `status` printed bare numbers. `.name` is stable across both the
# pre-3.11 and post-3.11 behaviour and across aiplatform_v1 / v1beta1.
SUCCEEDED = "PIPELINE_STATE_SUCCEEDED"
TERMINAL = {SUCCEEDED, "PIPELINE_STATE_FAILED", "PIPELINE_STATE_CANCELLED"}


def state_name(state) -> str:
    """"PIPELINE_STATE_SUCCEEDED" for whatever the SDK hands back: enum member, bare int, or string."""
    name = getattr(state, "name", None)
    if isinstance(name, str) and name.startswith("PIPELINE_STATE_"):
        return name
    text = str(state)
    if "PIPELINE_STATE_" in text:                       # "PipelineState.PIPELINE_STATE_SUCCEEDED"
        return "PIPELINE_STATE_" + text.split("PIPELINE_STATE_", 1)[1]
    try:                                                 # a plain 4, or "4"
        from google.cloud.aiplatform_v1.types import PipelineState
        return PipelineState(int(text)).name
    except Exception:
        return text


def state_label(state) -> str:
    """What to print: SUCCEEDED, FAILED, RUNNING ..."""
    return state_name(state).replace("PIPELINE_STATE_", "") or "UNSPECIFIED"


def credentials():
    """Application Default Credentials if they exist, otherwise the token gcloud already holds.

    `gcloud auth login` does NOT create ADC - that is a second, separate browser flow
    (`gcloud auth application-default login`). Everything else in this repo authenticates as the gcloud
    CLI, so requiring a different credential just for this one script would be a trap for whoever runs it
    next. The fallback token is short-lived (about an hour), which is ample for submitting a run but is the
    reason `--wait` on a long run should use ADC.
    """
    import google.auth
    try:
        creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        return creds, "application default credentials"
    except Exception:
        from google.oauth2.credentials import Credentials
        r = subprocess.run(["gcloud", "auth", "print-access-token"], capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit("  no credentials: run `gcloud auth login` (or `gcloud auth application-default login`)")
        return Credentials(token=r.stdout.strip()), "gcloud access token (expires in ~1h)"


# ---------------------------------------------------------------- CLI
def do_compile(a) -> int:
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    compiler.Compiler().compile(build_pipeline(a.image), str(out))
    spec = yaml.safe_load(out.read_text())
    images = sorted({e["container"]["image"] for e in spec["deploymentSpec"]["executors"].values()})
    print(f"  compiled {out}  ({out.stat().st_size // 1024} KB)")
    print(f"  components: {', '.join(sorted(spec['components']))}")
    print(f"  image(s):   {', '.join(images)}")
    return 0


def do_run(a) -> int:
    from google.cloud import aiplatform

    run_name = a.run_name or f"scope-{time.strftime('%Y%m%d-%H%M%S')}"
    template = Path(a.out)
    compiler.Compiler().compile(build_pipeline(a.image), str(template))
    pipeline_root = a.pipeline_root or f"gs://{a.bucket}/pipeline-root"
    params = {"run_name": run_name, "wandb_project": a.wandb_project, "wandb_mode": a.wandb_mode,
              "max_false_refusal": a.max_false_refusal,
              "min_restricted_recall": a.min_restricted_recall, "latency_n": a.latency_n}

    print(f"  project        {a.project}\n  region         {a.region}\n  pipeline_root  {pipeline_root}")
    print(f"  image          {a.image}\n  job id         {run_name}\n  caching        {not a.no_cache}")
    print(f"  parameters     {json.dumps(params)}")
    if a.service_account:
        print(f"  service acct   {a.service_account}")
    if a.dry_run:
        print("  --dry-run: compiled only, nothing submitted")
        return 0

    creds, how = credentials()
    print(f"  credentials    {how}")
    aiplatform.init(project=a.project, location=a.region, staging_bucket=f"gs://{a.bucket}",
                    credentials=creds)
    job = aiplatform.PipelineJob(display_name=PIPELINE_NAME, template_path=str(template),
                                 pipeline_root=pipeline_root, parameter_values=params,
                                 job_id=run_name, enable_caching=not a.no_cache,
                                 project=a.project, location=a.region, credentials=creds)
    job.submit(service_account=a.service_account or None)
    print(f"\n  submitted: {job.resource_name}")
    print(f"  console:   https://console.cloud.google.com/vertex-ai/locations/{a.region}/pipelines/runs/"
          f"{run_name}?project={a.project}")
    if a.wait:
        job.wait()
        name = state_name(job.state)
        print(f"  final state: {state_label(job.state)}")
        if name == SUCCEEDED:
            return 0
        if name not in TERMINAL:
            # job.wait() returned without the run reaching a terminal state (a timeout, or a state the SDK
            # does not model). Not a success, and not the same thing as a failure either.
            print(f"  the run has not finished: {state_label(job.state)}")
        return 1
    return 0


def do_status(a) -> int:
    """`gcloud ai pipeline-jobs` does not exist in every gcloud version, so this goes through the SDK."""
    from google.cloud import aiplatform

    creds, how = credentials()
    aiplatform.init(project=a.project, location=a.region, credentials=creds)
    jobs = aiplatform.PipelineJob.list(order_by="create_time desc", project=a.project, location=a.region,
                                       credentials=creds)[:a.limit]
    if not jobs:
        print(f"  no pipeline runs in {a.project}/{a.region}")
        return 0
    for j in jobs:
        print(f"  {j.name:28} {state_label(j.state):10} {j.create_time:%Y-%m-%d %H:%M}")
    return 0


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--image", default=os.getenv("TRAINING_IMAGE"), required=not os.getenv("TRAINING_IMAGE"),
                       help="the model-training image, e.g. "
                            "us-central1-docker.pkg.dev/PROJECT/betterpaws/model-training:SHA")
        p.add_argument("--out", default="scope_pipeline.yaml")

    c = sub.add_parser("compile", help="compile the pipeline to YAML; no cloud access needed")
    common(c)
    c.set_defaults(fn=do_compile)

    r = sub.add_parser("run", help="compile and submit one run to Vertex AI Pipelines")
    common(r)
    r.add_argument("--project", default=os.getenv("GCP_PROJECT"), required=not os.getenv("GCP_PROJECT"))
    r.add_argument("--region", default=os.getenv("GCP_REGION", DEFAULT_REGION))
    r.add_argument("--bucket", default=os.getenv("GCS_BUCKET"), required=not os.getenv("GCS_BUCKET"),
                   help="bucket name without gs://; holds the pipeline root and every artifact")
    r.add_argument("--pipeline-root", default=os.getenv("PIPELINE_ROOT"),
                   help="default gs://BUCKET/pipeline-root")
    r.add_argument("--service-account", default=os.getenv("PIPELINE_SERVICE_ACCOUNT"))
    r.add_argument("--run-name", default=None, help="job id; default scope-YYYYmmdd-HHMMSS")
    r.add_argument("--wandb-project", default=os.getenv("WANDB_PROJECT", "betterpaws-scope-classifier"))
    r.add_argument("--wandb-mode", default=os.getenv("WANDB_MODE", "offline"),
                   choices=["online", "offline", "disabled"])
    r.add_argument("--max-false-refusal", type=float, default=0.05)
    # 0.5: the gate the recorded run (scope-20261112-163911) used, about twice the rule guard's 0.23 on val.
    # At 0.0 the evaluate step could never fail on recall, so a regressed model would pass the pipeline.
    r.add_argument("--min-restricted-recall", type=float,
                   default=float(os.getenv("MIN_RESTRICTED_RECALL", "0.5")))
    r.add_argument("--latency-n", type=int, default=40)
    r.add_argument("--no-cache", action="store_true", help="recompute steps that have cached results")
    r.add_argument("--wait", action="store_true", help="block until the run finishes")
    r.add_argument("--dry-run", action="store_true")
    r.set_defaults(fn=do_run)

    s_ = sub.add_parser("status", help="list recent pipeline runs")
    s_.add_argument("--project", default=os.getenv("GCP_PROJECT"), required=not os.getenv("GCP_PROJECT"))
    s_.add_argument("--region", default=os.getenv("GCP_REGION", DEFAULT_REGION))
    s_.add_argument("--limit", type=int, default=10)
    s_.set_defaults(fn=do_status)
    return ap


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
