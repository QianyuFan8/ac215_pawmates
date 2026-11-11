"""setup_monitoring.py: the definitions are consistent with the app's log events (no GCP calls)."""
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("setup_monitoring", ROOT / "src/deployment/setup_monitoring.py")
mon = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mon)
APP = "\n".join(p.read_text() for p in [*(ROOT / "src/api-service/app").rglob("*.py"), ROOT / "src/rag-service/app.py"])


def test_every_metric_event_is_emitted_by_the_app():
    for m in mon.LOG_METRICS:
        for ev in re.findall(r'jsonPayload\.event="(\w+)"', m["filter"]):
            assert f'"{ev}"' in APP, f"{m['name']} counts event {ev}, which the app never logs"


def test_alerts_and_dashboard_only_use_defined_metrics():
    defined = {m["name"] for m in mon.LOG_METRICS}
    text = repr(mon.alert_policies({"bp-api": "a", "bp-frontend": "b"}, [])) + repr(mon.dashboard())
    used = set(re.findall(r"logging\.googleapis\.com/user/(\w+)", text))
    assert used and used <= defined


def test_uptime_checks_target_the_service_hosts():
    c = mon.uptime_checks({"bp-api": "https://bp-api-x.a.run.app", "bp-frontend": "https://bp-frontend-x.a.run.app"})
    assert [(x["monitoredResource"]["labels"]["host"], x["httpCheck"]["path"]) for x in c] == [
        ("bp-api-x.a.run.app", "/health"), ("bp-frontend-x.a.run.app", "/")]


def test_dry_run_calls_nothing():
    out = subprocess.run([sys.executable, str(ROOT / "src/deployment/setup_monitoring.py"), "--dry-run"],
                         capture_output=True, text=True, check=True).stdout
    assert out.count("PUT https://logging") == len(mon.LOG_METRICS) and "BetterPaws production" in out


def test_cloud_run_services_log_json():
    sh = (ROOT / "src/deployment/deploy_cloudrun.sh").read_text()
    assert sh.count("LOG_FORMAT=json") == 2    # bp-rag env and api_env (bp-api + seed job)
