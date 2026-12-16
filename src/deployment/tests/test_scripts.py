"""Static checks on the deployment scripts (no GCP calls):  cd src/deployment && uv run pytest"""
import json
import os
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
SCRIPTS = sorted(HERE.glob("*.sh"))


def test_scripts_parse():
    for s in SCRIPTS:
        subprocess.run(["bash", "-n", str(s)], check=True)


def test_scripts_fail_fast():
    """errexit, nounset and pipefail on every script. deploy_cloudrun.sh also sets -E, so that its ERR
    trap is inherited by the step functions; match on the flags rather than one exact spelling."""
    for s in SCRIPTS:
        line = next((l for l in s.read_text().splitlines() if l.startswith("set -")), "")
        flags = line.removeprefix("set -").split()[0] if line else ""
        assert {"e", "u"} <= set(flags), f"{s.name}: {line!r}"
        assert "pipefail" in line, f"{s.name}: {line!r}"


def test_vm_startup_installs_docker():
    text = (HERE / "vm_startup.sh").read_text()
    assert "get.docker.com" in text and "git" in text


def test_helper_scripts_require_their_argument():
    for name in ("create_vm.sh", "ssh_vm.sh", "add_member.sh", "deploy_cloudrun.sh"):
        r = subprocess.run(["bash", str(HERE / name)], capture_output=True, text=True)
        assert r.returncode != 0 and "usage" in r.stderr, name


def test_no_service_account_keys_created():
    for s in SCRIPTS:
        assert "keys create" not in s.read_text(), f"{s.name} must not create JSON keys"


def test_cloud_run_deploy_matches_the_tutorial():
    """Public services use --no-invoker-iam-check (no allUsers binding), Gemini runs on the service's own
    identity (LLM_API_KEY=adc), and rag/chromadb stay private."""
    text = "\n".join(l for l in (HERE / "deploy_cloudrun.sh").read_text().splitlines() if not l.lstrip().startswith("#"))
    assert "allUsers" not in text and "--allow-unauthenticated" not in text
    assert text.count("--no-invoker-iam-check") == 2          # bp-api, bp-frontend
    assert text.count("--no-allow-unauthenticated") == 2      # bp-chromadb, bp-rag
    assert "LLM_API_KEY=adc" in text


def test_deploy_rejects_unknown_step():
    r = subprocess.run(["bash", str(HERE / "deploy_cloudrun.sh"), "nope"], capture_output=True, text=True,
                       cwd=HERE.parents[1])
    assert r.returncode != 0 and "unknown step" in r.stderr


@pytest.mark.parametrize(("step", "has_schema_job", "refresh_fails", "expected"), [
    ("up", True, False, ["stack export", "refresh", "up"]),
    ("up", False, False, ["stack export", "up"]),
    ("up", True, True, ["stack export", "refresh"]),
    ("preview", True, False, ["preview"]),
])
def test_gke_deploy_reconciles_only_the_recorded_schema_job(tmp_path, step, has_schema_job, refresh_fails, expected):
    job_urn = "urn:pulumi:prod::betterpaws-k8s::kubernetes:batch/v1:Job::db-job"
    other_urn = "urn:pulumi:prod::betterpaws-k8s::kubernetes:apps/v1:Deployment::api"
    resources = [{"urn": other_urn}]
    if has_schema_job:
        resources.append({"urn": job_urn})
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"deployment": {"resources": resources}}))
    log = tmp_path / "commands.log"
    commands = {
        "gcloud": "#!/bin/bash\n[[ \"$*\" != *'storage cat'* ]]\n",
        "kubectl": "#!/bin/bash\n",
        "pulumi": """#!/bin/bash
case "$4 $5" in
  "stack export") echo "stack export" >> "$CALLS"; cat "$STATE" ;;
  "refresh --target")
    echo "refresh $6 $7" >> "$CALLS"
    if [[ "$REFRESH_FAILS" == 1 ]]; then exit 1; fi ;;
  "up --yes") echo up >> "$CALLS" ;;
  "preview --diff") echo preview >> "$CALLS" ;;
esac
""",
    }
    for name, source in commands.items():
        executable = tmp_path / name
        executable.write_text(source)
        executable.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "TAG": "testtag",
           "CALLS": str(log), "STATE": str(state), "REFRESH_FAILS": str(int(refresh_fails))}
    result = subprocess.run(["bash", str(HERE / "k8s" / "k8s.sh"), step], env=env, capture_output=True, text=True)
    assert (result.returncode != 0) == refresh_fails, result.stderr
    calls = log.read_text().splitlines()
    assert calls == [f"refresh {job_urn} --yes" if item == "refresh" else item for item in expected]


@pytest.mark.parametrize(("failed", "deleted"), [("1", True), ("", False)])
def test_gke_deploy_retry_deletes_only_a_failed_schema_job_of_its_own_tag(tmp_path, failed, deleted):
    """A rerun of the same commit meets the Job that failed (same name): it is deleted before `pulumi up`."""
    log = tmp_path / "commands.log"
    commands = {
        "gcloud": "#!/bin/bash\n[[ \"$*\" != *'storage cat'* ]]\n",
        "kubectl": """#!/bin/bash
echo "kubectl $*" >> "$CALLS"
if [[ "$*" == *"get job"* ]]; then printf '%s' "$FAILED"; fi
""",
        "pulumi": """#!/bin/bash
case "$4 $5" in
  "stack export") echo '{"deployment": {"resources": []}}' ;;
  "up --yes") echo up >> "$CALLS" ;;
esac
""",
    }
    for name, source in commands.items():
        executable = tmp_path / name
        executable.write_text(source)
        executable.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "TAG": "abc1234", "CALLS": str(log), "FAILED": failed}
    result = subprocess.run(["bash", str(HERE / "k8s" / "k8s.sh"), "up"], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    calls = log.read_text().splitlines()
    assert calls[0].startswith("kubectl -n betterpaws get job db-check-abc1234 ")
    assert ("kubectl -n betterpaws delete job db-check-abc1234 --wait=true" in calls) == deleted
    assert calls[-1] == "up"
