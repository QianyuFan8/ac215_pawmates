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


HOST = "1.2.3.4.sslip.io"
IDS = {"api /health": "live1", "api /health/ready": "ready1", "frontend /": "fe1"}


def test_uptime_checks_target_the_public_address():
    c = mon.uptime_checks(HOST)
    assert [(x["monitoredResource"]["labels"]["host"], x["httpCheck"]["path"]) for x in c] == [
        (HOST, "/health"), (HOST, "/health/ready"), (HOST, "/")]


def test_api_checks_need_the_apis_body_not_just_a_200():
    """The web app answers 200 for unknown paths, so only the body proves the API answered."""
    for c in mon.uptime_checks(HOST):
        matchers = c.get("contentMatchers", [])
        if c["displayName"].endswith(("/health", "/health/ready")):
            assert matchers == [{"content": '"ok":true', "matcher": "CONTAINS_STRING"}]
        else:
            assert not matchers


def test_the_ingress_routes_every_checked_path_to_the_right_service():
    """The checks go through the load balancer, so each path must reach the service it is meant to check."""
    infra = (ROOT / "src/deployment/k8s/infra.py").read_text()
    routes = dict(re.findall(r'"path": "([^"]+)", "path_type": "\w+",\s*"backend": \{"service": \{"name": "(\w+)"', infra))
    for svc, path, _ in mon.UPTIME_TARGETS:
        prefix = max((p for p in routes if path == p or path.startswith(p.rstrip("/") + "/")), key=len)
        assert routes[prefix] == svc, f"{path} goes to {routes[prefix]}, not {svc}"


def test_metrics_read_only_the_services_structured_logs():
    """GKE files plain stderr text as ERROR, so every metric must be limited to the apps' own JSON lines."""
    for m in mon.LOG_METRICS:
        assert m["filter"].startswith(mon.APP), m["name"]
    assert 'namespace_name="betterpaws"' in mon.APP and "cloud_run" not in repr(mon.LOG_METRICS)


def test_api_errors_and_latency_come_from_the_load_balancer_backend_of_api():
    text = repr(mon.alert_policies(IDS, [])) + repr(mon.dashboard())
    assert "loadbalancing.googleapis.com/https/request_count" in text and "-betterpaws-api-8000-" in mon.LB_API
    assert "run.googleapis.com" not in text, "a Cloud Run metric is left over"


def test_readiness_is_checked_and_only_2xx_passes():
    """/health/ready returns 503 when the database is unreachable or the schema is behind, so the check has to
    treat anything but 2xx as a failure - that is the whole point of adding it."""
    ready = [c for c in mon.uptime_checks(HOST) if c["httpCheck"]["path"] == "/health/ready"]
    assert len(ready) == 1
    assert ready[0]["httpCheck"]["acceptedResponseStatusCodes"] == [{"statusClass": "STATUS_CLASS_2XX"}]
    assert ready[0]["timeout"] == "60s", "readiness opens a database connection: it needs longer than liveness"


def test_each_check_has_a_unique_key_so_two_api_checks_do_not_collide():
    """check_ids used to be keyed by service name alone, which would have silently dropped one bp-api check
    and its alert."""
    labels = [mon.check_label(c["displayName"]) for c in mon.uptime_checks(HOST)]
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
    policies = [p["displayName"] for p in mon.alert_policies({"api /health": "live1"}, [])]
    assert not any("readiness" in n for n in policies)
    for p in mon.alert_policies(IDS, []):
        assert p["conditions"], f"{p['displayName']} has no conditions"


def test_every_policy_and_check_is_upserted_by_display_name():
    """upsert() replaces by displayName, so re-running the script is idempotent. That only holds if every
    object has a stable, unique displayName."""
    names = [c["displayName"] for c in mon.uptime_checks(HOST)] + \
            [p["displayName"] for p in mon.alert_policies(IDS, [])] + [mon.dashboard()["displayName"]]
    assert len(names) == len(set(names)), "duplicate displayName: upsert would overwrite the wrong object"
    assert all(n.startswith(mon.PREFIX) or n == "BetterPaws production" for n in names)


def test_dry_run_calls_nothing():
    out = subprocess.run([sys.executable, str(ROOT / "src/deployment/setup_monitoring.py"), "--dry-run"],
                         capture_output=True, text=True, check=True).stdout
    assert out.count("PUT https://logging") == len(mon.LOG_METRICS) and "BetterPaws production" in out


def test_the_pods_log_json():
    infra = (ROOT / "src/deployment/k8s/infra.py").read_text()
    assert infra.count('"LOG_FORMAT": "json"') == 2    # api_env and rag_env


class FakeApi:
    """Records calls; serves a fixed list of existing uptime checks."""
    def __init__(self, existing):
        self.existing, self.calls = existing, []

    def list(self, url, key):
        return self.existing

    def call(self, method, url, body=None):
        self.calls.append((method, url))
        return {"name": f"projects/p/uptimeCheckConfigs/new{len(self.calls)}"} if method == "POST" else {}


def check(name, host):
    return {"name": f"projects/p/uptimeCheckConfigs/{name.replace(' ', '')}{host[:2]}",
            "displayName": mon.PREFIX + name, "monitoredResource": {"labels": {"host": host}}}


def test_checks_on_another_address_are_replaced_and_left_for_deletion():
    """Moving from Cloud Run (or from sslip.io to a domain): the address of a check cannot be edited, so new
    checks are created, and the old ones are returned to be deleted after the alert policies moved off them."""
    old = [check("bp-api /health", "bp-api-x.a.run.app"), check("api /health", "old.sslip.io")]
    current = check("frontend /", HOST)
    api = FakeApi([*old, current])
    ids, stale = mon.apply_uptime_checks(api, HOST)
    assert {x["displayName"] for x in stale} == {x["displayName"] for x in old}
    assert [m for m, _ in api.calls].count("POST") == 2 and [m for m, _ in api.calls].count("PATCH") == 1
    assert ids["frontend /"] == current["name"].rsplit("/", 1)[-1] and set(ids) == set(IDS)
    assert not any(m == "DELETE" for m, _ in api.calls), "deleting before the policies move would be refused"


def test_the_default_address_is_the_configured_domain(tmp_path):
    cfg = tmp_path / "Pulumi.prod.yaml"
    cfg.write_text("config:\n  betterpaws-k8s:dbJob: check\n  betterpaws-k8s:domain: betterpaws.duckdns.org\n")
    assert mon.configured_domain(cfg) == "betterpaws.duckdns.org"
    cfg.write_text("config:\n  betterpaws-k8s:dbJob: check\n")
    assert mon.configured_domain(cfg) == ""
    assert mon.configured_domain(tmp_path / "missing.yaml") == ""
    assert mon.configured_domain() == "betterpaws.duckdns.org", "the stack config names the public address"
