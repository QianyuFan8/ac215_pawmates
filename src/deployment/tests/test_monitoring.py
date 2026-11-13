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
    text = repr(mon.alert_policies(IDS, [])) + repr(mon.dashboard())
    used = set(re.findall(r"logging\.googleapis\.com/user/(\w+)", text))
    assert used and used <= defined


URLS = {"bp-api": "https://bp-api-x.a.run.app", "bp-frontend": "https://bp-frontend-x.a.run.app"}
IDS = {"bp-api /health": "live1", "bp-api /health/ready": "ready1", "bp-frontend /": "fe1"}


def test_uptime_checks_target_the_service_hosts():
    c = mon.uptime_checks(URLS)
    assert [(x["monitoredResource"]["labels"]["host"], x["httpCheck"]["path"]) for x in c] == [
        ("bp-api-x.a.run.app", "/health"), ("bp-api-x.a.run.app", "/health/ready"), ("bp-frontend-x.a.run.app", "/")]


def test_readiness_is_checked_and_only_2xx_passes():
    """/health/ready returns 503 when the database is unreachable or the schema is behind, so the check has to
    treat anything but 2xx as a failure - that is the whole point of adding it."""
    ready = [c for c in mon.uptime_checks(URLS) if c["httpCheck"]["path"] == "/health/ready"]
    assert len(ready) == 1
    assert ready[0]["httpCheck"]["acceptedResponseStatusCodes"] == [{"statusClass": "STATUS_CLASS_2XX"}]
    assert ready[0]["timeout"] == "60s", "readiness opens a database connection: it needs longer than liveness"


def test_each_check_has_a_unique_key_so_two_bp_api_checks_do_not_collide():
    """check_ids used to be keyed by service name alone, which would have silently dropped one bp-api check
    and its alert."""
    labels = [mon.check_label(c["displayName"]) for c in mon.uptime_checks(URLS)]
    assert len(labels) == len(set(labels)) == 3
    assert mon.READINESS_LABEL in labels


def test_liveness_and_readiness_open_different_incidents():
    """A database failure must not be reported as 'service down': the runbooks are different."""
    policies = {p["displayName"]: p for p in mon.alert_policies(IDS, [])}
    down = next(p for n, p in policies.items() if "service down" in n)
    ready = next(p for n, p in policies.items() if "readiness" in n)

    def ids(p):
        return {cid for c in p["conditions"]
                for cid in re.findall(r'check_id="(\w+)"', c["conditionThreshold"]["filter"])}

    assert ids(ready) == {"ready1"}, "the readiness policy must watch only the readiness check"
    assert "ready1" not in ids(down), "the readiness check must not also fire 'service down'"
    assert ids(down) == {"live1", "fe1"}
    assert ready["severity"] == "CRITICAL"
    assert "migrate" in ready["documentation"]["content"], "the runbook must say how to apply the migration"
    assert "is_persona" in ready["documentation"]["content"]


def test_no_readiness_check_means_no_orphan_policy():
    """Idempotency and partial runs: with no readiness check id, the policy is left out rather than created
    with an empty condition list (which the API rejects)."""
    policies = [p["displayName"] for p in mon.alert_policies({"bp-api /health": "live1"}, [])]
    assert not any("readiness" in n for n in policies)
    for p in mon.alert_policies(IDS, []):
        assert p["conditions"], f"{p['displayName']} has no conditions"


def test_every_policy_and_check_is_upserted_by_display_name():
    """upsert() replaces by displayName, so re-running the script is idempotent. That only holds if every
    object has a stable, unique displayName."""
    names = [c["displayName"] for c in mon.uptime_checks(URLS)] + \
            [p["displayName"] for p in mon.alert_policies(IDS, [])] + [mon.dashboard()["displayName"]]
    assert len(names) == len(set(names)), "duplicate displayName: upsert would overwrite the wrong object"
    assert all(n.startswith(mon.PREFIX) or n == "BetterPaws production" for n in names)


def test_dry_run_calls_nothing():
    out = subprocess.run([sys.executable, str(ROOT / "src/deployment/setup_monitoring.py"), "--dry-run"],
                         capture_output=True, text=True, check=True).stdout
    assert out.count("PUT https://logging") == len(mon.LOG_METRICS) and "BetterPaws production" in out


def test_cloud_run_services_log_json():
    sh = (ROOT / "src/deployment/deploy_cloudrun.sh").read_text()
    assert sh.count("LOG_FORMAT=json") == 2    # bp-rag env and api_env (bp-api + seed job)
