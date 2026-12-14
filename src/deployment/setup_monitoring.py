#!/usr/bin/env python3
"""Production monitoring for the GKE deployment, as code (DEPLOY_K8S.md "Monitoring").

Creates or updates, in place (safe to run again):
  log-based metrics  from the app's structured logs (jsonPayload.event = ask | rag_answer | agent_decision | ...)
  uptime checks      api /health, api /health/ready and the web page, on the public address, every 5 minutes
                     from several regions
  alert policies     service down, database or schema unavailable, API 5xx errors, slow Ask answers, Gemini
                     fallbacks, application errors, pods restarting
  dashboard          "BetterPaws production": traffic, latency, Ask stages, agent decisions, errors, pods, CPU,
                     memory, Cloud SQL

    python3 src/deployment/setup_monitoring.py                       # after k8s.sh up
    python3 src/deployment/setup_monitoring.py --host app.example.org    # after moving to a domain name
    python3 src/deployment/setup_monitoring.py --email you@example.com   # + email notifications for the alerts
    python3 src/deployment/setup_monitoring.py --test-alert           # write 3 test fallback events -> alert fires
    python3 src/deployment/setup_monitoring.py --dry-run              # print what would be sent, call nothing

The public address defaults to `domain` in src/deployment/k8s/Pulumi.prod.yaml (the name the Ingress serves),
or <static IP betterpaws-ip>.sslip.io when no domain is set.
Uptime checks on any other address (the Cloud Run ones from Milestone 4, or the old name after --host) are
deleted at the end, once no alert policy refers to them.

Standard library only. Uses the access token of the signed-in gcloud account (a project owner).
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

PROJECT = os.getenv("PROJECT_ID", "ac215-project-509923")
REGION = os.getenv("REGION", "us-central1")
LOGGING = f"https://logging.googleapis.com/v2/projects/{PROJECT}"
MONITORING = f"https://monitoring.googleapis.com/v3/projects/{PROJECT}"
DASHBOARDS = f"https://monitoring.googleapis.com/v1/projects/{PROJECT}/dashboards"
PREFIX = "BetterPaws: "
CLUSTER, NAMESPACE, STATIC_IP = "betterpaws", "betterpaws", "betterpaws-ip"
POD = f'resource.type="k8s_container" AND resource.labels.namespace_name="{NAMESPACE}"'
# Only the services' own structured lines (obs.py writes service=bp-api / bp-rag). GKE files any plain text on
# stderr as ERROR - library warnings at startup, the ONNX runtime - so severity alone would count noise.
APP = f'{POD} AND jsonPayload.service:"bp-"'
# Time series of a log-based metric carry the log entry's resource
SERIES = 'resource.type="k8s_container"'
# The load balancer in front of the Ingress; its backend for the api Service is named k8s1-<hash>-betterpaws-api-8000-<hash>
LB = 'resource.type="https_lb_rule"'
LB_API = f'{LB} AND resource.label.backend_target_name=has_substring("-{NAMESPACE}-api-8000-")'


def user(name):
    return f"logging.googleapis.com/user/{name}"


# ------------------------------------------------------------------ log-based metrics
def _dist(name, desc, filt, field, labels=()):
    return {"name": name, "description": desc, "filter": filt, "valueExtractor": f"EXTRACT(jsonPayload.{field})",
            "labelExtractors": {k: f"EXTRACT({v})" for k, v in labels},
            "metricDescriptor": {"metricKind": "DELTA", "valueType": "DISTRIBUTION", "unit": "ms",
                                 "labels": [{"key": k} for k, _ in labels]},
            # 50 ms .. ~2 min in 20 buckets: enough resolution for p50/p95 of 1-15 s answers
            "bucketOptions": {"exponentialBuckets": {"numFiniteBuckets": 20, "growthFactor": 1.5, "scale": 50}}}


def _count(name, desc, filt, labels=()):
    return {"name": name, "description": desc, "filter": filt,
            "labelExtractors": {k: f"EXTRACT({v})" for k, v in labels},
            "metricDescriptor": {"metricKind": "DELTA", "valueType": "INT64", "unit": "1",
                                 "labels": [{"key": k} for k, _ in labels]}}


LOG_METRICS = [
    _dist("betterpaws_ask_latency_ms", "Ask BetterPaws: end-to-end answer time seen by the user (bp-api)",
          f'{APP} AND jsonPayload.event="ask"', "latency_ms", [("outcome", "jsonPayload.outcome")]),
    _dist("betterpaws_rag_llm_ms", "Ask: Gemini generation time inside bp-rag",
          f'{APP} AND jsonPayload.event="rag_answer" AND jsonPayload.llm_ms:*', "llm_ms"),
    _dist("betterpaws_rag_rerank_ms", "Ask: cross-encoder rerank time inside bp-rag",
          f'{APP} AND jsonPayload.event="rag_answer" AND jsonPayload.rerank_ms:*', "rerank_ms"),
    _count("betterpaws_agent_decisions", "Record & Reconcile agent decisions on new notes (new, duplicate, conflict, ...)",
           f'{APP} AND jsonPayload.event="agent_decision"',
           [("decision", "jsonPayload.decision"), ("extractor", "jsonPayload.extractor")]),
    _count("betterpaws_llm_fallbacks", "Gemini call failed and a fallback answered (rules extractor, extractive answer, "
           "count-only report)", f'{APP} AND jsonPayload.event="llm_fallback"', [("component", "jsonPayload.component")]),
    _count("betterpaws_app_errors", "ERROR log lines written by the BetterPaws services (structured logs only)",
           f'{APP} AND severity>=ERROR', [("service", "jsonPayload.service")]),
]


# ------------------------------------------------------------------ uptime checks
# (service, path, timeout), all on the one public address: the Ingress sends /health* to api and / to frontend.
# /health is liveness: the process answers. /health/ready also opens a database connection and compares the
# schema with the code, so it gets a longer timeout - and it is the only check that can see the failure that once
# took production down: /health returned 200 while every database route returned 500 because a migration had not
# been applied.
UPTIME_TARGETS = (("api", "/health", "30s"), ("api", "/health/ready", "60s"), ("frontend", "/", "30s"))
# The body must come from the API: the web app answers 200 for any path it does not know, so a status code alone
# would pass if the Ingress ever stopped sending /health to api. Both health routes start with {"ok":true.
API_BODY = '"ok":true'
READINESS_LABEL = "api /health/ready"


def check_label(display_name: str) -> str:
    """The key a check is known by: service AND path, because api has two of them."""
    return display_name.removeprefix(PREFIX)


def uptime_checks(host):
    out = []
    for svc, path, timeout in UPTIME_TARGETS:
        out.append({"displayName": f"{PREFIX}{svc} {path}",
                    "monitoredResource": {"type": "uptime_url", "labels": {"project_id": PROJECT, "host": host}},
                    # only 2xx passes, so /health/ready returning 503 (database down, or schema behind) fails
                    "httpCheck": {"path": path, "port": 443, "useSsl": True, "validateSsl": True,
                                  "requestMethod": "GET", "acceptedResponseStatusCodes": [{"statusClass": "STATUS_CLASS_2XX"}]},
                    **({"contentMatchers": [{"content": API_BODY, "matcher": "CONTAINS_STRING"}]} if svc == "api" else {}),
                    "period": "300s", "timeout": timeout,
                    "checkerType": "STATIC_IP_CHECKERS"})
    return out


# ------------------------------------------------------------------ alert policies
def _threshold(name, filt, aligner, reducer, value, period="300s", group=(), duration="0s"):
    agg = {"alignmentPeriod": period, "perSeriesAligner": aligner, "crossSeriesReducer": reducer}
    if group:
        agg["groupByFields"] = list(group)
    return {"displayName": name, "conditionThreshold": {
        "filter": filt, "aggregations": [agg], "comparison": "COMPARISON_GT", "thresholdValue": value,
        "duration": duration, "trigger": {"count": 1}}}


def alert_policies(check_ids, channels):
    def policy(name, severity, conditions, runbook):
        return {"displayName": PREFIX + name, "severity": severity, "combiner": "OR", "conditions": conditions,
                "notificationChannels": channels, "alertStrategy": {"autoClose": "1800s"},
                "documentation": {"mimeType": "text/markdown", "content": runbook}}

    def failing(label, cid):
        return _threshold(f"{label} uptime check failing",
                          f'metric.type="monitoring.googleapis.com/uptime_check/check_passed" AND resource.type="uptime_url" '
                          f'AND metric.label.check_id="{cid}"',
                          "ALIGN_NEXT_OLDER", "REDUCE_COUNT_FALSE", 1, period="600s", group=["resource.label.*"])

    # Liveness and readiness are different incidents with different runbooks: "the process is gone" versus
    # "the process is fine but cannot serve". Keeping them apart is the point of the readiness check.
    uptime = [failing(label, cid) for label, cid in check_ids.items() if label != READINESS_LABEL]
    readiness = [failing(READINESS_LABEL, cid) for label, cid in check_ids.items() if label == READINESS_LABEL]
    return [
        policy("service down (uptime check)", "CRITICAL", uptime,
               "api `/health` or the web page failed from more than one region: the pods are not answering, or "
               "the load balancer has no healthy backend. (A database or schema problem opens the separate "
               "'database or schema unavailable' incident instead.)\n\n"
               "Check, in the deployment container: `bash src/deployment/k8s/k8s.sh status` (pods Running and "
               "Ready? Ingress address? certificate Active?) and the pod logs in Logs Explorer "
               "(`resource.type=\"k8s_container\" resource.labels.namespace_name=\"betterpaws\"`). "
               "Roll back: DEPLOY_K8S.md → Rollback."),
        *([policy("database or schema unavailable (readiness)", "CRITICAL", readiness,
                  "`/health/ready` is failing while `/health` may still pass: the process is up but cannot serve.\n\n"
                  "Look at the response body first - it says which:\n\n"
                  "* `\"db\": \"unreachable\"` - Cloud SQL is down, stopped, or the connection is misconfigured. "
                  "Check `gcloud sql instances describe betterpaws-pg` (state RUNNABLE?) and the api pod's "
                  "`cloud-sql-proxy` container logs.\n"
                  "* `\"schema\": \"behind\"` with a list of missing files - the deployed code needs a migration the "
                  "database never received. This is what took production down once already: every database route "
                  "returned 500 with `column \"is_persona\" does not exist` while `/health` stayed 200. "
                  "Apply it deliberately:\n\n"
                  "        bash src/deployment/k8s/k8s.sh migrate   # in the deployment container\n\n"
                  "Migrations are never applied by a deployment (DEPLOY_K8S.md → Database). Back up Cloud SQL "
                  "first if the database holds anything you cannot recreate.")] if readiness else []),
        policy("bp-api 5xx errors", "ERROR", [_threshold(
            "more than 3 server errors in 5 minutes",
            f'{LB_API} AND metric.type="loadbalancing.googleapis.com/https/request_count" '
            'AND metric.label.response_code_class=500', "ALIGN_SUM", "REDUCE_SUM", 3)],
               "Users are getting server errors from the API (counted at the load balancer, so a pod that is down "
               "counts too). Logs: `jsonPayload.event=\"server_error\"` shows the route and status. "
               "504/503 on /api/ask = rag slow or down; 500 = a crash (stack trace in the same log line); "
               "502 on /api/pets/{pet_id}/observations/audio = Speech-to-Text; 502 with no log line = no ready "
               "api pod behind the load balancer."),
        policy("Ask answers slow (p95 > 15 s)", "WARNING", [_threshold(
            "p95 Ask latency above 15 s over 10 minutes",
            f'{SERIES} AND metric.type="{user("betterpaws_ask_latency_ms")}"',
            "ALIGN_DELTA", "REDUCE_PERCENTILE_95", 15000, period="600s")],
               "Ask BetterPaws answers take too long. Dashboard → 'Ask: where the time goes' shows whether Gemini "
               "(betterpaws_rag_llm_ms) or the reranker (betterpaws_rag_rerank_ms) is slow, and 'CPU per "
               "container' whether rag is saturated. More rag replicas: `k8s.sh scale rag 2`."),
        policy("Gemini fallbacks", "WARNING", [_threshold(
            "a Gemini call failed and a fallback answered",
            f'{SERIES} AND metric.type="{user("betterpaws_llm_fallbacks")}"', "ALIGN_SUM", "REDUCE_SUM", 0)],
               "Gemini (Vertex AI) calls are failing, so notes use the rule-based extractor, Ask returns extractive "
               "answers and reports lose the summary paragraph. Logs: `jsonPayload.event=\"llm_fallback\"` has the error "
               "(PermissionDenied = role Agent Platform User missing; 429 = quota)."),
        policy("application errors", "ERROR", [_threshold(
            "more than 2 ERROR log lines in 5 minutes",
            f'{SERIES} AND metric.type="{user("betterpaws_app_errors")}"', "ALIGN_SUM", "REDUCE_SUM", 2,
            group=["metric.label.service"])],
               "A BetterPaws service is logging errors. Logs Explorer: "
               f"`{APP} AND severity>=ERROR`, grouped in Error Reporting."),
        policy("pods restarting", "ERROR", [_threshold(
            "a container restarted more than once in 10 minutes",
            f'{POD} AND metric.type="kubernetes.io/container/restart_count"', "ALIGN_DELTA", "REDUCE_SUM", 1,
            period="600s", group=["resource.label.container_name"])],
               "A container keeps restarting (crash loop, or killed for running out of memory). "
               "`kubectl -n betterpaws get pods` shows the restart count and `kubectl -n betterpaws describe pod "
               "<pod>` the last state (OOMKilled? Error?); the logs of the previous run: `kubectl -n betterpaws "
               "logs <pod> -c <container> --previous`."),
    ]


# ------------------------------------------------------------------ dashboard
def _chart(title, sets, kind="LINE", y=""):
    return {"title": title, "xyChart": {"chartOptions": {"mode": "COLOR"}, "yAxis": {"label": y, "scale": "LINEAR"},
                                        "dataSets": [{"plotType": kind, "legendTemplate": legend, "minAlignmentPeriod": "60s",
                                                      "timeSeriesQuery": {"timeSeriesFilter": {"filter": f, "aggregation": a}}}
                                                     for f, a, legend in sets]}}


def _agg(aligner, reducer, group=(), period="60s"):
    a = {"alignmentPeriod": period, "perSeriesAligner": aligner, "crossSeriesReducer": reducer}
    if group:
        a["groupByFields"] = list(group)
    return a


def dashboard():
    ask = f'{SERIES} AND metric.type="{user("betterpaws_ask_latency_ms")}"'
    tiles = [
        _chart("API requests per second by response class (load balancer)", [(
            f'{LB_API} AND metric.type="loadbalancing.googleapis.com/https/request_count"',
            _agg("ALIGN_RATE", "REDUCE_SUM", ["metric.label.response_code_class"]), "${metric.labels.response_code_class}")],
            "STACKED_BAR", "req/s"),
        _chart("API request latency (ms, load balancer)", [
            (f'{LB_API} AND metric.type="loadbalancing.googleapis.com/https/total_latencies"', _agg("ALIGN_DELTA", r), name)
            for r, name in (("REDUCE_PERCENTILE_50", "p50"), ("REDUCE_PERCENTILE_95", "p95"))], y="ms"),
        _chart("Ask: end-to-end answer time (ms)", [
            (ask, _agg("ALIGN_DELTA", r, period="300s"), name)
            for r, name in (("REDUCE_PERCENTILE_50", "p50"), ("REDUCE_PERCENTILE_95", "p95"))], y="ms"),
        _chart("Ask: where the time goes (p50, ms)", [
            (f'{SERIES} AND metric.type="{user(m)}"', _agg("ALIGN_DELTA", "REDUCE_PERCENTILE_50", period="300s"), name)
            for m, name in (("betterpaws_rag_llm_ms", "Gemini"), ("betterpaws_rag_rerank_ms", "rerank"))], y="ms"),
        _chart("Agent decisions on new notes", [(
            f'{SERIES} AND metric.type="{user("betterpaws_agent_decisions")}"',
            _agg("ALIGN_SUM", "REDUCE_SUM", ["metric.label.decision"], period="300s"), "${metric.labels.decision}")],
            "STACKED_BAR", "decisions"),
        _chart("Errors and Gemini fallbacks", [
            (f'{SERIES} AND metric.type="{user("betterpaws_app_errors")}"',
             _agg("ALIGN_SUM", "REDUCE_SUM", ["metric.label.service"], period="300s"), "errors ${metric.labels.service}"),
            (f'{SERIES} AND metric.type="{user("betterpaws_llm_fallbacks")}"',
             _agg("ALIGN_SUM", "REDUCE_SUM", ["metric.label.component"], period="300s"), "fallback ${metric.labels.component}")],
            "STACKED_BAR", "count"),
        _chart("Running containers per service (one per pod)", [(
            f'{POD} AND metric.type="kubernetes.io/container/uptime"',
            _agg("ALIGN_MAX", "REDUCE_COUNT", ["resource.label.container_name"]), "${resource.labels.container_name}")],
            y="containers"),
        _chart("CPU per container (cores)", [(
            f'{POD} AND metric.type="kubernetes.io/container/cpu/core_usage_time"',
            _agg("ALIGN_RATE", "REDUCE_SUM", ["resource.label.container_name"]), "${resource.labels.container_name}")],
            y="cores"),
        _chart("Memory per container (bytes)", [(
            f'{POD} AND metric.type="kubernetes.io/container/memory/used_bytes" '
            'AND metric.label.memory_type="non-evictable"',
            _agg("ALIGN_MEAN", "REDUCE_SUM", ["resource.label.container_name"]), "${resource.labels.container_name}")],
            y="bytes"),
        _chart("Cloud SQL CPU utilization", [(
            'resource.type="cloudsql_database" AND metric.type="cloudsql.googleapis.com/database/cpu/utilization"',
            _agg("ALIGN_MEAN", "REDUCE_MEAN"), "betterpaws-pg")], y="fraction"),
    ]
    return {"displayName": "BetterPaws production",
            "mosaicLayout": {"columns": 12, "tiles": [{"xPos": (i % 2) * 6, "yPos": (i // 2) * 4, "width": 6, "height": 4,
                                                        "widget": w} for i, w in enumerate(tiles)]}}


# ------------------------------------------------------------------ REST helpers
class Api:
    def __init__(self, dry_run):
        self.dry = dry_run
        self.token = None if dry_run else subprocess.run(["gcloud", "auth", "print-access-token"], check=True,
                                                         capture_output=True, text=True).stdout.strip()

    def call(self, method, url, body=None):
        if self.dry:
            if method != "GET":
                print(f"  {method} {url}\n{json.dumps(body, indent=1)[:4000]}")
            return {}
        req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
                                              "x-goog-user-project": PROJECT})
        for attempt in range(6):
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    return json.loads(r.read() or b"{}")
            except urllib.error.HTTPError as e:
                msg = e.read().decode()[:800]
                # a brand-new log-based metric can take a minute before alert policies may reference it
                if e.code in (400, 404) and "metric" in msg.lower() and "user/" in url + msg and attempt < 5:
                    time.sleep(20)
                    continue
                sys.exit(f"{method} {url} -> HTTP {e.code}\n{msg}")
        return {}

    def list(self, url, key):
        out, token = [], ""
        while True:
            r = self.call("GET", url + (f"?pageToken={token}" if token else ""))
            out += r.get(key, [])
            token = r.get("nextPageToken")
            if not token:
                return out

    def upsert(self, collection_url, key, obj, version_url=None, mask=None):
        """Create, or replace the one with the same displayName (keeps its id, history and incidents)."""
        same = [x for x in self.list(collection_url, key) if x.get("displayName") == obj["displayName"]]
        if not same:
            r = self.call("POST", collection_url, obj)
            print(f"  created  {obj['displayName']}")
            return r
        name = same[0]["name"]
        body = {**obj, "name": name, **({"etag": same[0]["etag"]} if "etag" in same[0] else {})}
        base = version_url or collection_url.rsplit("/projects/", 1)[0]
        r = self.call("PATCH", f"{base}/{name}" + (f"?updateMask={mask}" if mask else ""), body)
        print(f"  updated  {obj['displayName']}")
        return r


STACK_CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "k8s", "Pulumi.prod.yaml")


def configured_domain(path=STACK_CONFIG):
    """`betterpaws-k8s:domain` from the stack config (a flat `key: value` line; no YAML library needed)."""
    try:
        with open(path) as f:
            for line in f:
                key, _, value = line.strip().partition(":")
                if line.startswith("  betterpaws-k8s") and value.startswith("domain:"):
                    return value.split(":", 1)[1].strip().strip('"')
    except OSError:
        pass
    return ""


def public_host():
    """The address infra.py makes public: the configured domain, else <static IP>.sslip.io."""
    if domain := configured_domain():
        return domain
    ip = subprocess.run(["gcloud", "compute", "addresses", "describe", STATIC_IP, "--global", f"--project={PROJECT}",
                         "--format=value(address)"], check=True, capture_output=True, text=True).stdout.strip()
    return f"{ip}.sslip.io"


def apply_uptime_checks(api, host):
    """Create or update the checks on `host`. The address of a check cannot be changed in place, so a check
    whose address differs is replaced by a new one. Returns ({label: check id}, [checks to delete later])."""
    url = f"{MONITORING}/uptimeCheckConfigs"
    existing = [c for c in api.list(url, "uptimeCheckConfigs") if c.get("displayName", "").startswith(PREFIX)]
    ids, keep = {}, set()
    for c in uptime_checks(host):
        same = [x for x in existing if x["displayName"] == c["displayName"]
                and x.get("monitoredResource", {}).get("labels", {}).get("host") == host]
        if same:
            name = same[0]["name"]
            api.call("PATCH", f"https://monitoring.googleapis.com/v3/{name}"
                     "?updateMask=displayName,httpCheck,period,timeout,contentMatchers",
                     {**c, "name": name})
            print(f"  updated  {c['displayName']}")
        else:
            name = api.call("POST", url, c).get("name", "dry-run/uptimeCheckConfigs/" + check_label(c["displayName"]))
            print(f"  created  {c['displayName']}  ({host})")
        keep.add(name)
        ids[check_label(c["displayName"])] = name.rsplit("/", 1)[-1]
    stale = [x for x in existing if x["name"] not in keep]
    return ids, stale


def test_alert(api):
    """Three synthetic llm_fallback events on bp-api: the 'Gemini fallbacks' alert opens within a few minutes."""
    entries = [{"logName": f"projects/{PROJECT}/logs/stdout", "severity": "WARNING",
                "resource": {"type": "k8s_container",
                             "labels": {"project_id": PROJECT, "location": REGION, "cluster_name": CLUSTER,
                                        "namespace_name": NAMESPACE, "pod_name": "monitoring-test",
                                        "container_name": "api"}},
                "jsonPayload": {"event": "llm_fallback", "component": "monitoring_test", "synthetic": True,
                                "service": "bp-api",
                                "message": "llm_fallback component=monitoring_test (synthetic, from setup_monitoring.py)"}}
               for _ in range(3)]
    api.call("POST", "https://logging.googleapis.com/v2/entries:write", {"entries": entries})
    print("Wrote 3 synthetic llm_fallback events. Within ~5 minutes: Monitoring → Alerting shows an open incident "
          f"'{PREFIX}Gemini fallbacks' (and an email, if --email was used). It closes itself after 30 minutes.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--email", help="send alert notifications to this address")
    ap.add_argument("--test-alert", action="store_true", help="only write test events that fire the Gemini fallback alert")
    ap.add_argument("--dry-run", action="store_true", help="print the requests instead of sending them")
    ap.add_argument("--host", default=os.getenv("MONITOR_HOST"),
                    help="public address of the app (default: the domain in Pulumi.prod.yaml, else <static IP>.sslip.io)")
    a = ap.parse_args()
    api = Api(a.dry_run)
    if a.test_alert:
        return test_alert(api)

    print("== 1/6 log-based metrics (from the services' structured logs)")
    for m in LOG_METRICS:   # metrics.update creates the metric if it does not exist
        api.call("PUT", f"{LOGGING}/metrics/{m['name']}", m)
        print(f"  {m['name']}")

    print("== 2/6 notification channel")
    channels = []
    if a.email:
        mine = [c for c in api.list(f"{MONITORING}/notificationChannels", "notificationChannels")
                if c.get("type") == "email" and c.get("labels", {}).get("email_address") == a.email]
        ch = mine[0] if mine else api.call("POST", f"{MONITORING}/notificationChannels", {
            "type": "email", "displayName": f"{PREFIX}alerts email", "labels": {"email_address": a.email}})
        channels = [ch["name"]] if ch.get("name") else []
        print("  email channel ready" if channels else "  (dry run)")
    else:
        print("  none (alerts open incidents in the console; add --email to also get emails)")

    host = a.host or ("example.sslip.io" if a.dry_run else public_host())
    print(f"== 3/6 uptime checks on https://{host}")
    check_ids, stale = apply_uptime_checks(api, host)

    print("== 4/6 alert policies")
    for p in alert_policies(check_ids, channels):
        api.upsert(f"{MONITORING}/alertPolicies", "alertPolicies", p, version_url="https://monitoring.googleapis.com/v3")

    print("== 5/6 dashboard")
    api.upsert(DASHBOARDS, "dashboards", dashboard(), version_url="https://monitoring.googleapis.com/v1")

    print("== 6/6 uptime checks on other addresses (no alert policy uses them any more)")
    for x in stale:
        api.call("DELETE", f"https://monitoring.googleapis.com/v3/{x['name']}")
        print(f"  deleted  {x['displayName']}  ({x.get('monitoredResource', {}).get('labels', {}).get('host')})")
    if not stale:
        print("  none")

    print(f"""
Done. In the console (project {PROJECT}):
  Dashboard : https://console.cloud.google.com/monitoring/dashboards?project={PROJECT}   -> "BetterPaws production"
  Alerts    : https://console.cloud.google.com/monitoring/alerting?project={PROJECT}
  Uptime    : https://console.cloud.google.com/monitoring/uptime?project={PROJECT}
  Metrics   : https://console.cloud.google.com/logs/metrics?project={PROJECT}
Log-based metrics count from now on; send a few notes and Ask questions to see data.""")


if __name__ == "__main__":
    main()
