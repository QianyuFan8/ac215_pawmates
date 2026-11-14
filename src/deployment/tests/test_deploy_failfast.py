"""A failed build must stop the deployment, not be followed by a push and an exit status of 0.

`deploy_cloudrun.sh` dispatched its steps as `"$s" || { echo "STEP FAILED"; exit 1; }`, which reads as
fail-fast and is the opposite: a shell function called as the left side of `||` runs with **errexit
disabled for its whole body**. A failed `docker build` therefore did not stop `build()`; the `docker push`
on the next line ran and pushed whatever already carried that tag, the remaining images built and pushed,
and the function returned the status of its last command -- 0. `deploy_cloudrun.sh all` then deployed a
stale image and reported success.

These tests run the real script with `docker` and `gcloud` replaced by stubs on PATH. Nothing touches a
cloud resource: the stubs only append their argv to a log file.
"""
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = "src/deployment/deploy_cloudrun.sh"

STUB = """#!/bin/bash
echo "$(basename "$0") $*" >> "$FAKE_LOG"
{body}
exit 0
"""


@pytest.fixture
def deploy(tmp_path):
    """run(steps, fail_on=...) -> (exit code, [commands the script ran])"""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "cmds.log"

    def _write(name, body=""):
        f = bindir / name
        f.write_text(STUB.format(body=body))
        f.chmod(0o755)

    def run(steps, fail_build=None, fail_push=None):
        body = ""
        if fail_build:
            body += (f'if [ "$1" = build ]; then case "$*" in *{fail_build}*) '
                     f'echo "simulated build failure" >&2; exit 1;; esac; fi\n')
        if fail_push:
            body += (f'if [ "$1" = push ]; then case "$*" in *{fail_push}*) '
                     f'echo "simulated push failure" >&2; exit 1;; esac; fi\n')
        _write("docker", body)
        _write("gcloud")
        log.write_text("")
        env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}",
               "FAKE_LOG": str(log), "TAG": "testtag"}
        r = subprocess.run(["bash", SCRIPT, *steps], cwd=ROOT, env=env,
                           capture_output=True, text=True)
        return r, [l for l in log.read_text().splitlines() if l]
    return run


def test_a_failed_build_is_not_followed_by_a_push(deploy):
    """The specific defect: `docker push` ran after `docker build` failed, pushing a stale tag."""
    r, cmds = deploy(["build"], fail_build="api-service/Dockerfile")
    assert r.returncode != 0, "a failed build must fail the script"
    assert not any(c.startswith("docker push") for c in cmds), f"pushed anyway: {cmds}"


def test_a_failed_build_stops_the_remaining_images(deploy):
    r, cmds = deploy(["build"], fail_build="api-service/Dockerfile")
    assert len([c for c in cmds if c.startswith("docker build")]) == 1
    assert not any("rag" in c or "frontend" in c for c in cmds)


def test_a_failed_build_stops_the_later_steps(deploy):
    """`deploy_cloudrun.sh build api` must not deploy bp-api when the image never built."""
    r, cmds = deploy(["build", "api"], fail_build="api-service/Dockerfile")
    assert r.returncode != 0
    assert not any("run deploy bp-api" in c for c in cmds), f"deployed anyway: {cmds}"


def test_a_failed_push_stops_everything_after_it(deploy):
    r, cmds = deploy(["build"], fail_push="data-processor")
    assert r.returncode != 0
    assert len([c for c in cmds if c.startswith("docker build")]) == 3    # api, rag, data-processor
    assert not any("frontend" in c for c in cmds)


def test_the_failing_step_is_named(deploy):
    r, _ = deploy(["build"], fail_build="api-service/Dockerfile")
    assert "STEP FAILED: build" in r.stderr


def test_a_clean_run_still_builds_and_pushes_everything(deploy):
    """The fix must not turn a working deployment into a failure."""
    r, cmds = deploy(["build"])
    assert r.returncode == 0, r.stderr
    assert len([c for c in cmds if c.startswith("docker build")]) == 5
    assert len([c for c in cmds if c.startswith("docker push")]) == 5


def test_the_chroma_image_carries_the_kb_and_is_what_gets_deployed(deploy):
    """bp-chromadb lost its vectors whenever Cloud Run replaced the instance; the KB now lives in the image.
    It is built FROM the data-processor image of the same tag, so that image must be built first, and the
    chroma step must deploy it rather than the stock chromadb/chroma image."""
    r, cmds = deploy(["build", "chroma"])
    assert r.returncode == 0, r.stderr
    builds = [c for c in cmds if c.startswith("docker build")]
    order = [next(i for i, c in enumerate(builds) if f"src/{d}/Dockerfile" in c) for d in ("data-processor", "chromadb")]
    assert order[0] < order[1]
    chroma_build = builds[order[1]]
    assert "PROCESSOR_IMAGE=us-central1-docker.pkg.dev/ac215-project-509923/betterpaws/data-processor:testtag" in chroma_build
    deploy_cmd = next(c for c in cmds if c.startswith("gcloud") and "run deploy bp-chromadb" in c)
    assert "--image=us-central1-docker.pkg.dev/ac215-project-509923/betterpaws/chroma:testtag" in deploy_cmd


def test_all_no_longer_reloads_the_kb_into_a_running_instance(deploy):
    """The kb job only fills the instance that happens to be running; the image already has the KB."""
    r, cmds = deploy(["all"])
    assert not any("bp-kb-load" in c for c in cmds), [c for c in cmds if "bp-kb-load" in c]


def test_the_step_names_are_unchanged(deploy):
    """The command-line interface is part of DEPLOY.md and the teammates' muscle memory."""
    r, _ = deploy(["definitely-not-a-step"])
    assert r.returncode != 0
    text = (ROOT / SCRIPT).read_text()
    for step in ("build", "chroma", "rag", "kb", "api", "frontend", "migrate", "migrate_check",
                 "ready_gate", "seed", "urls", "smoke", "status", "cleanup", "first", "all"):
        assert f"{step})" in text or f"|{step}|" in text or f"{step}|" in text, step


def test_the_dispatcher_does_not_call_a_step_through_a_logical_operator():
    """A regression guard on the shape itself: `"$s" ||` re-disables errexit inside the function."""
    body = (ROOT / SCRIPT).read_text()
    lines = [l for l in body.splitlines() if not l.lstrip().startswith("#")]
    for l in lines:
        assert '"$s" ||' not in l and '"$s" &&' not in l, l
    assert "set -Eeuo pipefail" in body, "the ERR trap needs -E to be inherited by the step functions"
