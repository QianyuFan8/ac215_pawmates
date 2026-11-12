"""What the compiled pipeline says it will do, asserted against the YAML rather than trusted.

These tests need no cloud access and no credentials: compilation is offline, and the compiled spec is the
contract Vertex executes. The expensive mistakes here are silent ones - an accelerator nobody asked for, a
step reading a sealed split, a stale image - so each gets an assertion.
"""
import json

import pytest
import yaml
from kfp import compiler

import pipeline

IMAGE = "us-central1-docker.pkg.dev/example/betterpaws/model-training:abc1234"


@pytest.fixture(scope="module")
def spec(tmp_path_factory):
    out = tmp_path_factory.mktemp("c") / "p.yaml"
    compiler.Compiler().compile(pipeline.build_pipeline(IMAGE), str(out))
    return yaml.safe_load(out.read_text())


def _executors(spec):
    return spec["deploymentSpec"]["executors"]


def _container(spec, stage):
    for e in _executors(spec).values():
        if stage in e["container"]["args"][:1]:
            return e["container"]
    raise AssertionError(f"no executor runs stage {stage}")


# ---------------------------------------------------------------- shape
def test_the_pipeline_has_exactly_the_three_steps(spec):
    assert set(spec["components"]) == {"comp-prepare-data", "comp-train-model", "comp-evaluate"}
    assert spec["pipelineInfo"]["name"] == pipeline.PIPELINE_NAME


def test_every_step_runs_the_same_image(spec):
    assert {e["container"]["image"] for e in _executors(spec).values()} == {IMAGE}


def test_every_step_runs_the_stage_cli_and_nothing_else(spec):
    """The steps are thin wrappers around src/model-training/stages.py. If a step ever grows its own
    inline script, the training logic has started living in two places."""
    for stage in ("prepare", "train", "evaluate"):
        c = _container(spec, stage)
        assert c["command"] == ["python", pipeline.STAGES]
        assert c["args"][0] == stage


def test_the_steps_run_in_order_and_share_one_features_directory(spec):
    """train and evaluate both read `prepare`'s features. Embedding twice would double the only part of
    the pipeline that costs real CPU, and two embeddings of the same question must not be able to differ."""
    tasks = spec["root"]["dag"]["tasks"]
    assert tasks["train-model"]["inputs"]["artifacts"]["features"]["taskOutputArtifact"] == {
        "outputArtifactKey": "features", "producerTask": "prepare-data"}
    ev = tasks["evaluate"]["inputs"]["artifacts"]
    assert ev["features"]["taskOutputArtifact"]["producerTask"] == "prepare-data"
    assert ev["model"]["taskOutputArtifact"]["producerTask"] == "train-model"
    assert set(tasks["evaluate"]["dependentTasks"]) == {"prepare-data", "train-model"}


# ---------------------------------------------------------------- cost
def test_nothing_requests_an_accelerator(spec):
    """A GPU would cost real money to embed 810 sentences and fit 12 logistic regressions."""
    for name, e in _executors(spec).items():
        assert "accelerator" not in e["container"].get("resources", {}), name
    blob = json.dumps(spec).lower()
    for word in ("accelerator", "nvidia", "_gpu", "tpu_v"):   # not "tpu": it is a substring of "output"
        assert word not in blob, f"the compiled pipeline mentions {word}"


def test_each_step_asks_for_the_resources_the_module_declares(spec):
    want = {"prepare": pipeline.RESOURCES["prepare-data"], "train": pipeline.RESOURCES["train-model"],
            "evaluate": pipeline.RESOURCES["evaluate"]}
    for stage, r in want.items():
        res = _container(spec, stage)["resources"]
        assert res["cpuLimit"] == float(r["cpu"])
        assert res["memoryLimit"] == float(r["memory"].rstrip("G"))


def test_prepare_gets_the_cores_because_embedding_is_what_uses_them(spec):
    p = float(_container(spec, "prepare")["resources"]["cpuLimit"])
    t = float(_container(spec, "train")["resources"]["cpuLimit"])
    assert p > t, "embedding is ~99% of the pipeline's CPU; the sweep is 12 fits on a 643x384 matrix"


def test_a_transient_failure_is_retried_once_but_not_forever(spec):
    for task in spec["root"]["dag"]["tasks"].values():
        assert task["retryPolicy"]["maxRetryCount"] == 1


# ---------------------------------------------------------------- governance
def test_the_compiled_pipeline_never_names_a_sealed_split(spec):
    """challenge and gold are scored once, by hand, from train.py --final. A step that reads them inside a
    loop that selects a configuration has unsealed them."""
    blob = json.dumps(spec)
    assert "challenge" not in blob
    assert "gold" not in blob


def test_the_acceptance_thresholds_are_pipeline_parameters_with_the_documented_defaults(spec):
    params = spec["root"]["inputDefinitions"]["parameters"]
    assert params["max_false_refusal"]["defaultValue"] == 0.05, "docs/SCOPE_CLASSIFIER.md fixes this at 0.05"
    assert params["min_restricted_recall"]["defaultValue"] == 0.0
    assert params["wandb_mode"]["defaultValue"] == "offline"


def test_evaluate_publishes_the_numbers_a_later_step_would_gate_on(spec):
    out = spec["components"]["comp-evaluate"]["outputDefinitions"]
    assert set(out["parameters"]) == {"restricted_recall", "false_refusal", "macro_f1", "strategy"}
    assert out["artifacts"]["results"]["artifactType"]["schemaTitle"] == "system.Dataset"
    assert spec["components"]["comp-train-model"]["outputDefinitions"]["artifacts"]["model"][
        "artifactType"]["schemaTitle"] == "system.Model"


def test_wandb_runs_offline_by_default(spec):
    """A pipeline container has no W&B API key. Offline keeps the run, written into the artifact store,
    where `wandb sync` can upload it afterwards - rather than losing it or failing the step."""
    for stage in ("train", "evaluate"):
        assert "--wandb-dir" in _container(spec, stage)["args"]


# ---------------------------------------------------------------- CLI
def test_compile_writes_a_template_without_touching_the_cloud(tmp_path):
    out = tmp_path / "t.yaml"
    assert pipeline.main(["compile", "--image", IMAGE, "--out", str(out)]) == 0
    assert yaml.safe_load(out.read_text())["pipelineInfo"]["name"] == pipeline.PIPELINE_NAME


def test_dry_run_compiles_and_submits_nothing(tmp_path, capsys):
    out = tmp_path / "t.yaml"
    assert pipeline.main(["run", "--image", IMAGE, "--out", str(out), "--project", "p",
                          "--region", "us-central1", "--bucket", "b", "--dry-run"]) == 0
    assert out.exists()
    assert "nothing submitted" in capsys.readouterr().out


def test_the_pipeline_root_defaults_under_the_given_bucket(tmp_path, capsys):
    pipeline.main(["run", "--image", IMAGE, "--out", str(tmp_path / "t.yaml"), "--project", "p",
                   "--region", "us-central1", "--bucket", "my-bucket", "--dry-run"])
    assert "gs://my-bucket/pipeline-root" in capsys.readouterr().out
