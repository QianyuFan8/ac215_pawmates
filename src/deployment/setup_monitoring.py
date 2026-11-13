#!/usr/bin/env python3
"""Production monitoring for the Cloud Run deployment, as code (DEPLOY.md "Monitoring").

Creates or updates, in place (safe to run again):
  log-based metrics  from the app's structured logs (jsonPayload.event = ask | rag_answer | agent_decision | ...)
  uptime checks      bp-api /health and the bp-frontend page, every 5 minutes from several regions
  alert policies     API down, API 5xx errors, slow Ask answers, Gemini fallbacks, application errors
  dashboard          "BetterPaws production": traffic, latency, Ask stages, agent decisions, errors, instances

    python3 src/deployment/setup_monitoring.py                       # after deploy_cloudrun.sh
    python3 src/deployment/setup_monitoring.py --email you@example.com   # + email notifications for the alerts
    python3 src/deployment/setup_monitoring.py --test-alert           # write 3 test fallback events -> alert fires
    python3 src/deployment/setup_monitoring.py --dry-run              # print what would be sent, call nothing

Standard library only. Uses the access token of the signed-in gcloud account (a project owner).
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

PROJECT = os.getenv("PROJECT_ID", "ac215-project-509923")
REGION = os.getenv("REGION", "us-central1")
LOGGING = f"https://logging.googleapis.com/v2/projects/{PROJECT}"
MONITORING = f"https://monitoring.googleapis.com/v3/projects/{PROJECT}"
DASHBOARDS = f"https://monitoring.googleapis.com/v1/projects/{PROJECT}/dashboards"
PREFIX = "BetterPaws: "
RUN = 'resource.type="cloud_run_revision"'
APP_LOGS = (f'{RUN} AND (logName="projects/{PROJECT}/logs/run.googleapis.com%2Fstdout" '
            f'OR logName="projects/{PROJECT}/logs/run.googleapis.com%2Fstderr")')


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
          f'{RUN} AND jsonPayload.event="ask"', "latency_ms", [("outcome", "jsonPayload.outcome")]),
    _dist("betterpaws_rag_llm_ms", "Ask: Gemini generation time inside bp-rag",
          f'{RUN} AND jsonPayload.event="rag_answer" AND jsonPayload.llm_ms:*', "llm_ms"),
    _dist("betterpaws_rag_rerank_ms", "Ask: cross-encoder rerank time inside bp-rag",
          f'{RUN} AND jsonPayload.event="rag_answer" AND jsonPayload.rerank_ms:*', "rerank_ms"),
    _count("betterpaws_agent_decisions", "Record & Reconcile agent decisions on new notes (new, duplicate, conflict, ...)",
           f'{RUN} AND jsonPayload.event="agent_decision"',
           [("decision", "jsonPayload.decision"), ("extractor", "jsonPayload.extractor")]),
    _count("betterpaws_llm_fallbacks", "Gemini call failed and a fallback answered (rules extractor, extractive answer, "
           "count-only report)", f'{RUN} AND jsonPayload.event="llm_fallback"', [("component", "jsonPayload.component")]),
    _count("betterpaws_app_errors", "ERROR log lines written by the BetterPaws services (not Cloud Run's request log)",
           f'{APP_LOGS} AND resource.labels.service_name:"bp-" AND severity>=ERROR',
           [("service", "resource.labels.service_name")]),
]


# ------------------------------------------------------------------ uptime checks
# (service, path, timeout). /health is liveness: the process answers. /health/ready also opens a database
# connection and compares the schema with the code, so it needs longer than a plain cold start - and it is the
# only check that can see the failure that took production down: /health returned 200 while every database
# route returned 500 because a migration had not been applied.
UPTIME_TARGETS = (("bp-api", "/health", "30s"), ("bp-api", "/health/ready", "60s"), ("bp-frontend", "/", "30s"))
READINESS_LABEL = "bp-api /health/ready"


def check_label(display_name: str) -> str:
    """The key a check is known by: service AND path, because bp-api has two of them."""
    return display_name.removeprefix(PREFIX)


def uptime_checks(urls):
    out = []
    for svc, path, timeout in UPTIME_TARGETS:
        host = urllib.parse.urlparse(urls[svc]).netloc
        out.append({"displayName": f"{PREFIX}{svc} {path}",
                    "monitoredResource": {"type": "uptime_url", "labels": {"project_id": PROJECT, "host": host}},
                    # only 2xx passes, so /health/ready returning 503 (database down, or schema behind) fails
                    "httpCheck": {"path": path, "port": 443, "useSsl": True, "validateSsl": True,
                                  "requestMethod": "GET", "acceptedResponseStatusCodes": [{"statusClass": "STATUS_CLASS_2XX"}]},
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
               "bp-api `/health` or the web page failed from more than one region: the process itself is not "
               "answering. (A database or schema problem opens the separate 'database or schema unavailable' "
               "incident instead.)\n\n"
               "Check: `gcloud run services describe bp-api --region us-central1` (latest revision ready?), "
               "Cloud Run → bp-api → Logs for crashes on startup. Roll back: Revisions → Manage traffic."),
        *([policy("database or schema unavailable (readiness)", "CRITICAL", readiness,
                  "`/health/ready` is failing while `/health` may still pass: the process is up but cannot serve.\n\n"
                  "Look at the response body first - it says which:\n\n"
                  "* `\"db\": \"unreachable\"` - Cloud SQL is down, stopped, or the connection is misconfigured. "
                  "Check `gcloud sql instances describe betterpaws-pg` (state RUNNABLE?) and that bp-api still has "
                  "`--set-cloudsql-instances` and the `DATABASE_URL` secret.\n"
                  "* `\"schema\": \"behind\"` with a list of missing files - the deployed code needs a migration the "
                  "database never received. This is what took production down once already: every database route "
                  "returned 500 with `column \"is_persona\" does not exist` while `/health` stayed 200. "
                  "Apply it deliberately:\n\n"
                  "        bash src/deployment/deploy_cloudrun.sh migrate_check   # what is missing\n"
                  "        bash src/deployment/deploy_cloudrun.sh migrate         # apply it\n\n"
                  "Migrations are never applied by a deployment. Back up Cloud SQL first if the database holds "
                  "anything you cannot recreate.")] if readiness else []),
        policy("bp-api 5xx errors", "ERROR", [_threshold(
            "more than 3 server errors in 5 minutes",
            f'{RUN} AND resource.label.service_name="bp-api" AND metric.type="run.googleapis.com/request_count" '
            'AND metric.label.response_code_class="5xx"', "ALIGN_SUM", "REDUCE_SUM", 3)],
               "Users are getting server errors. Logs: `jsonPayload.event=\"server_error\"` shows the route and status. "
               "504/503 on /api/ask = bp-rag slow or down; 500 = a crash (stack trace in the same log line); "
               "502 on /api/pets/{pet_id}/observations/audio = Speech-to-Text."),
        policy("Ask answers slow (p95 > 15 s)", "WARNING", [_threshold(
            "p95 Ask latency above 15 s over 10 minutes",
            f'{RUN} AND metric.type="{user("betterpaws_ask_latency_ms")}"',
            "ALIGN_DELTA", "REDUCE_PERCENTILE_95", 15000, period="600s")],
               "Ask BetterPaws answers take too long. Dashboard → 'Ask: where the time goes' shows whether Gemini "
               "(betterpaws_rag_llm_ms) or the reranker (betterpaws_rag_rerank_ms) is slow. Cold starts: consider "
               "`gcloud run services update bp-rag --min-instances=1` during demos."),
        policy("Gemini fallbacks", "WARNING", [_threshold(
            "a Gemini call failed and a fallback answered",
            f'{RUN} AND metric.type="{user("betterpaws_llm_fallbacks")}"', "ALIGN_SUM", "REDUCE_SUM", 0)],
               "Gemini (Vertex AI) calls are failing, so notes use the rule-based extractor, Ask returns extractive "
               "answers and reports lose the summary paragraph. Logs: `jsonPayload.event=\"llm_fallback\"` has the error "
               "(PermissionDenied = role Agent Platform User missing; 429 = quota)."),
        policy("application errors", "ERROR", [_threshold(
            "more than 2 ERROR log lines in 5 minutes",
            f'{RUN} AND metric.type="{user("betterpaws_app_errors")}"', "ALIGN_SUM", "REDUCE_SUM", 2,
            group=["metric.label.service"])],
               "A BetterPaws service is logging errors. Logs Explorer: "
               "`resource.type=\"cloud_run_revision\" severity>=ERROR`, grouped in Error Reporting."),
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
    api = f'{RUN} AND resource.label.service_name="bp-api"'
    ask = f'{RUN} AND metric.type="{user("betterpaws_ask_latency_ms")}"'
    tiles = [
        _chart("bp-api requests per second by response class", [(
            f'{api} AND metric.type="run.googleapis.com/request_count"',
            _agg("ALIGN_RATE", "REDUCE_SUM", ["metric.label.response_code_class"]), "${metric.labels.response_code_class}")],
            "STACKED_BAR", "req/s"),
        _chart("bp-api request latency (ms)", [
            (f'{api} AND metric.type="run.googleapis.com/request_latencies"', _agg("ALIGN_DELTA", r), name)
            for r, name in (("REDUCE_PERCENTILE_50", "p50"), ("REDUCE_PERCENTILE_95", "p95"))], y="ms"),
        _chart("Ask: end-to-end answer time (ms)", [
            (ask, _agg("ALIGN_DELTA", r, period="300s"), name)
            for r, name in (("REDUCE_PERCENTILE_50", "p50"), ("REDUCE_PERCENTILE_95", "p95"))], y="ms"),
        _chart("Ask: where the time goes (p50, ms)", [
            (f'{RUN} AND metric.type="{user(m)}"', _agg("ALIGN_DELTA", "REDUCE_PERCENTILE_50", period="300s"), name)
            for m, name in (("betterpaws_rag_llm_ms", "Gemini"), ("betterpaws_rag_rerank_ms", "rerank"))], y="ms"),
        _chart("Agent decisions on new notes", [(
            f'{RUN} AND metric.type="{user("betterpaws_agent_decisions")}"',
            _agg("ALIGN_SUM", "REDUCE_SUM", ["metric.label.decision"], period="300s"), "${metric.labels.decision}")],
            "STACKED_BAR", "decisions"),
        _chart("Errors and Gemini fallbacks", [
            (f'{RUN} AND metric.type="{user("betterpaws_app_errors")}"',
             _agg("ALIGN_SUM", "REDUCE_SUM", ["metric.label.service"], period="300s"), "errors ${metric.labels.service}"),
            (f'{RUN} AND metric.type="{user("betterpaws_llm_fallbacks")}"',
             _agg("ALIGN_SUM", "REDUCE_SUM", ["metric.label.component"], period="300s"), "fallback ${metric.labels.component}")],
            "STACKED_BAR", "count"),
        _chart("Container instances per service", [(
            f'{RUN} AND metric.type="run.googleapis.com/container/instance_count"',
            _agg("ALIGN_MAX", "REDUCE_SUM", ["resource.label.service_name"]), "${resource.labels.service_name}")],
            y="instances"),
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


def service_urls():
    urls = {}
    for s in ("bp-api", "bp-frontend"):
        urls[s] = subprocess.run(["gcloud", "run", "services", "describe", s, f"--region={REGION}", f"--project={PROJECT}",
                                  "--format=value(status.url)"], check=True, capture_output=True, text=True).stdout.strip()
    return urls


def test_alert(api):
    """Three synthetic llm_fallback events on bp-api: the 'Gemini fallbacks' alert opens within a few minutes."""
    entries = [{"logName": f"projects/{PROJECT}/logs/run.googleapis.com%2Fstdout", "severity": "WARNING",
                "resource": {"type": "cloud_run_revision",
                             "labels": {"project_id": PROJECT, "service_name": "bp-api", "location": REGION,
                                        "revision_name": "monitoring-test", "configuration_name": "bp-api"}},
                "jsonPayload": {"event": "llm_fallback", "component": "monitoring_test", "synthetic": True,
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
    a = ap.parse_args()
    api = Api(a.dry_run)
    if a.test_alert:
        return test_alert(api)

    print("== 1/5 log-based metrics (from the services' structured logs)")
    for m in LOG_METRICS:   # metrics.update creates the metric if it does not exist
        api.call("PUT", f"{LOGGING}/metrics/{m['name']}", m)
        print(f"  {m['name']}")

    print("== 2/5 notification channel")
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

    print("== 3/5 uptime checks")
    urls = service_urls() if not a.dry_run else {"bp-api": "https://bp-api.example.run.app",
                                                    "bp-frontend": "https://bp-frontend.example.run.app"}
    check_ids = {}
    for c in uptime_checks(urls):
        r = api.upsert(f"{MONITORING}/uptimeCheckConfigs", "uptimeCheckConfigs", c,
                       version_url="https://monitoring.googleapis.com/v3",
                       mask="displayName,httpCheck,period,timeout")   # the monitored host itself cannot change
        label = check_label(c["displayName"])                      # "bp-api /health" vs "bp-api /health/ready"
        check_ids[label] = r.get("name", "dry-run/uptimeCheckConfigs/" + label.replace(" ", "")).rsplit("/", 1)[-1]

    print("== 4/5 alert policies")
    for p in alert_policies(check_ids, channels):
        api.upsert(f"{MONITORING}/alertPolicies", "alertPolicies", p, version_url="https://monitoring.googleapis.com/v3")

    print("== 5/5 dashboard")
    api.upsert(DASHBOARDS, "dashboards", dashboard(), version_url="https://monitoring.googleapis.com/v1")

    print(f"""
Done. In the console (project {PROJECT}):
  Dashboard : https://console.cloud.google.com/monitoring/dashboards?project={PROJECT}   -> "BetterPaws production"
  Alerts    : https://console.cloud.google.com/monitoring/alerting?project={PROJECT}
  Uptime    : https://console.cloud.google.com/monitoring/uptime?project={PROJECT}
  Metrics   : https://console.cloud.google.com/logs/metrics?project={PROJECT}
Log-based metrics count from now on; send a few notes and Ask questions to see data.""")


if __name__ == "__main__":
    main()
