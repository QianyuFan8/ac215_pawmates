"""The RAG data pipeline, asserted against its compiled YAML. Offline: no cloud access, no credentials.

The gate script inside `evaluate` is also run directly, against a hand-made eval.json, so the pass/fail
decision is tested without building an image.
"""
import json
import subprocess

import pytest
import yaml
from kfp import compiler

import rag_pipeline as rp

REG, TAG = "us-central1-docker.pkg.dev/example/betterpaws", "abc1234"


@pytest.fixture(scope="module")
def spec(tmp_path_factory):
    out = tmp_path_factory.mktemp("c") / "rag.yaml"
    compiler.Compiler().compile(rp.build_pipeline(rp.images_for(REG, TAG)), str(out))
    return yaml.safe_load(out.read_text())


def _container(spec, step):
    return spec["deploymentSpec"]["executors"][f"exec-{step}"]["container"]


def test_four_steps_in_order(spec):
    assert set(spec["components"]) == {f"comp-{s}" for s in ("collect", "preprocess", "index", "evaluate")}
    tasks = spec["root"]["dag"]["tasks"]
    chain = {"preprocess": ("raw", "collect"), "index": ("chunks", "preprocess"),
             "evaluate": ("vector_index", "index")}
    for task, (artifact, producer) in chain.items():
        assert tasks[task]["inputs"]["artifacts"][artifact]["taskOutputArtifact"] == {
            "outputArtifactKey": artifact, "producerTask": producer}


def test_each_step_runs_the_existing_service_image_and_entrypoint(spec):
    """The steps reuse the compose pipeline's images and modules; none reimplements chunking or retrieval."""
    want = {"collect": ("data-collector", ["python collect.py"]),
            "preprocess": ("data-processor", ["python -m pipeline.chunk"]),
            "index": ("data-processor", ["python -m pipeline.embed_load"]),
            "evaluate": ("rag", ["python -m pipeline.retrieve_demo", "python -m pipeline.eval_retrieval",
                                 "python -m pipeline.eval_scope"])}
    for step, (image, entrypoints) in want.items():
        c = _container(spec, step)
        assert c["image"] == f"{REG}/{image}:{TAG}"
        for e in entrypoints:
            assert e in c["args"][0], (step, e)


def test_the_index_is_embedded_chroma_not_a_server(spec):
    """No step may reach a ChromaDB server: evaluation must score the index this run built."""
    for step in ("index", "evaluate"):
        assert "CHROMA_PATH=" in _container(spec, step)["args"][0]
    assert "chroma.tar.gz" in _container(spec, "index")["args"][0]


def test_nothing_requests_an_accelerator(spec):
    blob = json.dumps(spec).lower()
    for word in ("accelerator", "nvidia", "_gpu"):
        assert word not in blob


def test_resources_match_the_module(spec):
    for step, r in rp.RESOURCES.items():
        res = _container(spec, step)["resources"]
        assert float(res["cpuLimit"]) == float(r["cpu"])


def test_gate_parameters_have_the_documented_defaults(spec):
    params = spec["root"]["inputDefinitions"]["parameters"]
    assert params["gate_mode"]["defaultValue"] == rp.GATE_MODE == "rerank"
    assert params["min_hit4"]["defaultValue"] == rp.MIN_HIT4
    assert params["min_mrr"]["defaultValue"] == rp.MIN_MRR


def test_nothing_is_published(spec):
    """The pipeline must not write to the production bucket or ChromaDB."""
    blob = json.dumps(spec)
    assert "STORAGE_BACKEND=gcs" not in blob
    assert "CHROMA_URL=http" not in blob


# ---------------------------------------------------------------- the gate itself
def _gate_script():
    """The python heredoc at the end of SH_EVALUATE."""
    body = rp.SH_EVALUATE.split("<<'EOF'\n", 1)[1]
    return body.rsplit("EOF", 1)[0]


def _run_gate(tmp_path, summary, mode="rerank", min_hit4=0.9, min_mrr=0.75):
    (tmp_path / "retrieval").mkdir()
    (tmp_path / "retrieval" / "eval.json").write_text(json.dumps({"summary": summary}))
    outs = [str(tmp_path / n) for n in ("hit1", "hit4", "mrr")]
    r = subprocess.run(["python", "-c", _gate_script(), str(tmp_path), mode, str(min_hit4), str(min_mrr), *outs],
                       capture_output=True, text=True)
    return r, outs


def _summary(hit4, mrr, modes=("vector", "bm25", "hybrid", "rerank")):
    return {m: {"all": {"hit1": 0.8, "hit4": hit4, "recall4": 0.9, "mrr": mrr, "n": 32}} for m in modes}


def test_gate_passes_at_the_committed_numbers(tmp_path):
    r, outs = _run_gate(tmp_path, _summary(0.969, 0.885))
    assert r.returncode == 0, r.stderr
    assert json.loads((tmp_path / "gate.json").read_text())["passed"] is True
    assert [open(o).read() for o in outs] == ["0.8", "0.969", "0.885"]


@pytest.mark.parametrize("hit4,mrr", [(0.875, 0.885), (0.969, 0.7)])
def test_gate_fails_below_either_threshold(tmp_path, hit4, mrr):
    r, _ = _run_gate(tmp_path, _summary(hit4, mrr))
    assert r.returncode == 1


def test_gate_fails_when_the_gated_mode_was_not_evaluated(tmp_path):
    """eval_retrieval drops `rerank` if the reranker fails to load; that must not pass on another mode."""
    r, _ = _run_gate(tmp_path, _summary(0.969, 0.885, modes=("vector", "bm25", "hybrid")))
    assert r.returncode != 0
    assert "was not evaluated" in r.stderr


def test_dry_run_submits_nothing(tmp_path, capsys):
    rc = rp.main(["run", "--registry", REG, "--tag", TAG, "--project", "p", "--bucket", "b",
                  "--out", str(tmp_path / "r.yaml"), "--dry-run"])
    assert rc == 0
    assert "nothing submitted" in capsys.readouterr().out
