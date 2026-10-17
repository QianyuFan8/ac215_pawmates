"""Static checks on the deployment scripts (no GCP calls):  cd src/deployment && uv run pytest"""
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
SCRIPTS = sorted(HERE.glob("*.sh"))


def test_scripts_parse():
    for s in SCRIPTS:
        subprocess.run(["bash", "-n", str(s)], check=True)


def test_scripts_fail_fast():
    for s in SCRIPTS:
        assert "set -euo pipefail" in s.read_text(), s.name


def test_vm_startup_installs_docker():
    text = (HERE / "vm_startup.sh").read_text()
    assert "get.docker.com" in text and "git" in text


def test_helper_scripts_require_their_argument():
    for name in ("create_vm.sh", "ssh_vm.sh", "add_member.sh"):
        r = subprocess.run(["bash", str(HERE / name)], capture_output=True, text=True)
        assert r.returncode != 0 and "usage" in r.stderr, name


def test_no_service_account_keys_created():
    for s in SCRIPTS:
        assert "keys create" not in s.read_text(), f"{s.name} must not create JSON keys"
