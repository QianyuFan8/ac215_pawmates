"""Static checks on the deployment scripts (no GCP calls):  cd src/deployment && uv run pytest"""
import subprocess
from pathlib import Path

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
