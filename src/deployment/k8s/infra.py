"""BetterPaws on Kubernetes (GKE Autopilot), as a Pulumi program.

The same images, runtime service accounts, secrets and settings as the Cloud Run deployment
(src/deployment/deploy_cloudrun.sh, DEPLOY.md); only the platform changes:

    Internet ─► Ingress (static IP, HTTPS, Google-managed certificates for <ip>.sslip.io and the domain name)
                  ├─ /api/* ─► api       FastAPI + Cloud SQL Auth Proxy sidecar ─► Cloud SQL betterpaws-pg
                  └─ /*     ─► frontend  nginx, the web app
                 api ─► rag (ClusterIP) ─► chromadb (ClusterIP, the knowledge base is built into the image)

What replaces what on Cloud Run:
  * Cloud Run service identity  -> Workload Identity: Kubernetes service accounts `api` and `rag` act as the Google
    service accounts bp-api and bp-rag. Still no JSON key anywhere.
  * --add-cloudsql-instances    -> a Cloud SQL Auth Proxy sidecar serving the same unix socket path
    (/cloudsql/<connection name>), so the DATABASE_URL secret is used unchanged.
  * private services + Run Invoker -> ClusterIP services plus NetworkPolicies: rag only from api, chromadb only
    from rag. Inside the cluster the URLs are http://, so the code sends no ID token (auth.py, vectordb.py).
  * Secret Manager --set-secrets -> a Kubernetes Secret filled from Secret Manager at `pulumi up`; Pulumi keeps
    it encrypted in its state (Cloud KMS).
  * the migrate-check step of deploy_cloudrun.sh `all` -> a Job per image tag that must succeed before the api
    Deployment is rolled out. Migrations are never applied implicitly: set `betterpaws-k8s:dbJob` to `migrate`.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import pulumi
import pulumi_gcp as gcp
import pulumi_kubernetes as k8s

NAMESPACE = "betterpaws"
CLOUD_SQL_PROXY = "gcr.io/cloud-sql-connectors/cloud-sql-proxy:2.28.2"
# Ranges of Google's load balancers and health checkers: they reach the pods directly (container-native load
# balancing), so the NetworkPolicy for the public pods has to let them in.
GOOGLE_LB_RANGES = ("35.191.0.0/16", "130.211.0.0/22")
DB_JOBS = {"check": ["-m", "app.scripts.migrate", "--check"],   # report only; fails when the database is behind
           "migrate": ["-m", "app.scripts.migrate"],            # apply migrations (no demo data)
           "seed": ["-m", "app.scripts.seed"]}                  # schema + migrations + demo households


DOMAIN = re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")


@dataclass(frozen=True)
class Settings:
    project: str
    region: str
    image_tag: str
    auth_mode: str = "google"
    google_client_id: str = ""
    demo_login: str = "1"
    db_job: str = "check"
    replicas: dict = field(default_factory=lambda: {"frontend": 1, "api": 1, "rag": 1})
    llm_model: str = "google/gemini-3.5-flash"
    # The approved scope classifier (Milestone 5): {"version", "uri", "sha256"} from approved.json in the models
    # bucket, set by k8s.sh. Empty = rag uses the copy baked into its image.
    scope_model: dict = field(default_factory=dict)
    # A domain name whose A record points at the static IP (e.g. betterpaws.duckdns.org): the public address.
    # It gets its own Google-managed certificate next to the <ip>.sslip.io one, which stays so that older links
    # keep working. Empty = the public address is <ip>.sslip.io.
    domain: str = ""

    def __post_init__(self):
        if self.db_job not in DB_JOBS:
            raise ValueError(f"dbJob must be one of {sorted(DB_JOBS)}, not {self.db_job!r}")
        if self.auth_mode not in ("google", "demo"):
            raise ValueError(f"authMode must be google or demo, not {self.auth_mode!r}")
        if self.auth_mode == "google" and not self.google_client_id:
            raise ValueError("authMode=google needs googleClientId")
        if self.scope_model:
            missing = {"version", "uri", "sha256"} - set(self.scope_model)
            if missing:
                raise ValueError(f"scopeModel is missing {sorted(missing)}")
            if not str(self.scope_model["uri"]).startswith(f"gs://{self.models_bucket}/"):
                raise ValueError(f"scopeModel uri must be in gs://{self.models_bucket}/")
        if self.domain and not DOMAIN.fullmatch(self.domain):
            raise ValueError(f"domain must be a lower-case host name such as app.example.org, not {self.domain!r}")

    @property
    def registry(self) -> str:
        return f"{self.region}-docker.pkg.dev/{self.project}/betterpaws"

    def image(self, name: str) -> str:
        return f"{self.registry}/{name}:{self.image_tag}"

    @property
    def bucket(self) -> str:
        return f"{self.project}-betterpaws"

    @property
    def models_bucket(self) -> str:
        return f"{self.project}-models"

    @property
    def cloudsql(self) -> str:
        return f"{self.project}:{self.region}:betterpaws-pg"

    def gsa(self, name: str) -> str:
        return f"{name}@{self.project}.iam.gserviceaccount.com"


def settings_from_config() -> Settings:
    gcp_cfg, cfg = pulumi.Config("gcp"), pulumi.Config()
    replicas = cfg.get_object("replicas") or {}
    return Settings(
        project=gcp_cfg.require("project"), region=gcp_cfg.require("region"),
        image_tag=cfg.require("imageTag"),
        auth_mode=cfg.get("authMode") or "google",
        google_client_id=cfg.get("googleClientId") or "",
        demo_login=cfg.get("demoLogin") or "1",
        db_job=cfg.get("dbJob") or "check",
        scope_model=cfg.get_object("scopeModel") or {},
        domain=cfg.get("domain") or "",
        replicas={"frontend": 1, "api": 1, "rag": 1, **replicas},
    )


# ---------------------------------------------------------------- settings shared with Cloud Run
def _env(pairs: dict) -> list[dict]:
    return [{"name": k, "value": str(v)} for k, v in pairs.items()]


def llm_env(s: Settings) -> dict:
    """Gemini on Vertex AI with the pod's own service account (Workload Identity): no key."""
    return {"LLM_API_KEY": "adc", "LLM_MODEL": s.llm_model,
            "LLM_BASE_URL": f"https://aiplatform.googleapis.com/v1/projects/{s.project}/locations/global/endpoints/openapi"}


def api_env(s: Settings) -> list[dict]:
    plain = {"GOOGLE_CLOUD_PROJECT": s.project, "STORAGE_BACKEND": "gcs", "GCS_BUCKET": s.bucket,
             "STT_BACKEND": "google", "STT_LOCATION": "global", "STT_MODEL": "long",
             "RAG_URL": f"http://rag.{NAMESPACE}.svc.cluster.local:8002", "REPORT_SUMMARY": "counts+llm",
             "APP_TZ": "America/New_York", "ARTIFACTS_DIR": "/tmp/artifacts", "LOG_FORMAT": "json",
             "K_SERVICE": "bp-api", **llm_env(s),
             "AUTH_MODE": s.auth_mode, "DEMO_LOGIN": s.demo_login, "GOOGLE_CLIENT_ID": s.google_client_id}
    secrets = [{"name": "DATABASE_URL", "value_from": {"secret_key_ref": {"name": "app-secrets", "key": "DATABASE_URL"}}}]
    if s.auth_mode == "google":
        secrets.append({"name": "SESSION_SECRET",
                        "value_from": {"secret_key_ref": {"name": "app-secrets", "key": "SESSION_SECRET"}}})
    return _env(plain) + secrets


def rag_env(s: Settings) -> list[dict]:
    approved = {}
    if s.scope_model:
        approved = {"SCOPE_MODEL_URI": s.scope_model["uri"], "SCOPE_MODEL_SHA256": s.scope_model["sha256"],
                    "SCOPE_MODEL_VERSION": s.scope_model["version"]}
    return _env({"CHROMA_URL": f"http://chromadb.{NAMESPACE}.svc.cluster.local:8000", "RAG_COLLECTION": "care_kb",
                 "RAG_MODE": "rerank", "RAG_MIN_SCORE": "0.35", "EMBED_BACKEND": "default",
                 "SCOPE_MODE": "hybrid", "SCOPE_TAU": "0.0", "SCOPE_REQUIRED": "1", "SCOPE_STRATEGY": "full",
                 "ANONYMIZED_TELEMETRY": "FALSE", "LLM_REASONING_EFFORT": "minimal", "LOG_FORMAT": "json",
                 "RAG_WARMUP": "sync", "K_SERVICE": "bp-rag", **llm_env(s), **approved})


# ---------------------------------------------------------------- Google Cloud: cluster, IP, identities
def kubeconfig(name, endpoint, ca) -> str:
    """kubectl config for the cluster; credentials come from gcloud through the GKE auth plugin, never a key."""
    return json.dumps({
        "apiVersion": "v1", "kind": "Config", "current-context": name,
        "clusters": [{"name": name, "cluster": {"server": f"https://{endpoint}", "certificate-authority-data": ca}}],
        "contexts": [{"name": name, "context": {"cluster": name, "user": name}}],
        "users": [{"name": name, "user": {"exec": {
            "apiVersion": "client.authentication.k8s.io/v1beta1", "command": "gke-gcloud-auth-plugin",
            "provideClusterInfo": True,
            "installHint": "use the deployment container: docker compose run --rm deployment"}}}],
    })


def google_cloud(s: Settings):
    api = gcp.projects.Service("container-api", service="container.googleapis.com", disable_on_destroy=False)
    cluster = gcp.container.Cluster(
        "betterpaws", name="betterpaws", location=s.region, enable_autopilot=True,
        release_channel={"channel": "REGULAR"},
        deletion_protection=False,          # `pulumi destroy` must be able to remove it after grading
        opts=pulumi.ResourceOptions(depends_on=[api]))
    ip = gcp.compute.GlobalAddress("betterpaws-ip", name="betterpaws-ip")
    # Workload Identity: the Kubernetes service account may act as the Google one. The cluster creates the
    # identity pool, so the bindings wait for it.
    for ksa, gsa in (("api", "bp-api"), ("rag", "bp-rag")):
        gcp.serviceaccount.IAMMember(
            f"workload-identity-{ksa}", service_account_id=f"projects/{s.project}/serviceAccounts/{s.gsa(gsa)}",
            role="roles/iam.workloadIdentityUser", member=f"serviceAccount:{s.project}.svc.id.goog[{NAMESPACE}/{ksa}]",
            opts=pulumi.ResourceOptions(depends_on=[cluster]))
    config = pulumi.Output.all(cluster.name, cluster.endpoint, cluster.master_auth.cluster_ca_certificate).apply(
        lambda a: kubeconfig(*a))
    provider = k8s.Provider("gke", kubeconfig=pulumi.Output.secret(config))
    return cluster, ip, provider


def secret_value(name: str) -> pulumi.Output:
    return pulumi.Output.secret(gcp.secretmanager.get_secret_version_output(secret=name).secret_data)


# ---------------------------------------------------------------- Kubernetes objects
def _meta(name: str, **extra) -> dict:
    return {"name": name, "namespace": NAMESPACE, "labels": {"app": name}, **extra}


def _resources(cpu: str, memory: str) -> dict:
    # Autopilot bills the requests and sets the limits to them
    return {"requests": {"cpu": cpu, "memory": memory}, "limits": {"cpu": cpu, "memory": memory}}


def _http_probe(path: str, port: int, **timing) -> dict:
    return {"http_get": {"path": path, "port": port}, "period_seconds": 10, "timeout_seconds": 5, **timing}


def cloud_sql_proxy(s: Settings) -> dict:
    """A native sidecar (an init container that keeps running): it starts before the app and does not keep a
    Job from completing. It serves /cloudsql/<connection name>, the socket path in the DATABASE_URL secret."""
    return {"name": "cloud-sql-proxy", "image": CLOUD_SQL_PROXY, "restart_policy": "Always",
            "args": ["--unix-socket=/cloudsql", "--structured-logs", "--health-check",
                     "--http-address=0.0.0.0", "--http-port=9090", s.cloudsql],
            "startup_probe": _http_probe("/startup", 9090, failure_threshold=30),
            "volume_mounts": [{"name": "cloudsql", "mount_path": "/cloudsql"}],
            "security_context": {"run_as_non_root": True, "allow_privilege_escalation": False},
            "resources": _resources("100m", "128Mi")}


def api_pod(s: Settings, command: list[str] | None = None, restart_policy: str = "Always") -> dict:
    app = {"name": "api", "image": s.image("api"), "env": api_env(s),
           "volume_mounts": [{"name": "cloudsql", "mount_path": "/cloudsql"}],
           "resources": _resources("1", "1Gi")}
    if command:
        app["command"] = ["python", *command]
    else:
        app.update(ports=[{"container_port": 8000}], lifecycle=LB_DRAIN,
                   startup_probe=_http_probe("/health", 8000, failure_threshold=30),
                   liveness_probe=_http_probe("/health", 8000),
                   # not ready while the database or its schema is not: the load balancer keeps the old pods
                   readiness_probe=_http_probe("/health/ready", 8000))
    return {"service_account_name": "api", "restart_policy": restart_policy,
            "init_containers": [cloud_sql_proxy(s)], "containers": [app],
            "volumes": [{"name": "cloudsql", "empty_dir": {}}]}


# Pods behind the load balancer (api, frontend). A new pod may land in a zone where the load balancer has no endpoint
# group yet; GKE then marks it load-balancer-ready before the load balancer can reach it. So a new pod must stay ready
# for LB_SETTLE_SECONDS before the old one goes, and a pod being removed keeps serving for LB_DRAIN_SECONDS while the
# load balancer drains it. Without these, the first CD rollout answered 502 for about a minute.
LB_SETTLE_SECONDS = 90
LB_DRAIN_SECONDS = 20
LB_DRAIN = {"pre_stop": {"sleep": {"seconds": LB_DRAIN_SECONDS}}}


def deployment(name: str, pod: dict, replicas: int, opts, behind_lb: bool = False) -> k8s.apps.v1.Deployment:
    spec = {"replicas": replicas, "selector": {"match_labels": {"app": name}},
            "template": {"metadata": {"labels": {"app": name}}, "spec": pod}}
    if behind_lb:
        spec.update(min_ready_seconds=LB_SETTLE_SECONDS,
                    strategy={"type": "RollingUpdate", "rolling_update": {"max_surge": 1, "max_unavailable": 0}})
    return k8s.apps.v1.Deployment(name, metadata=_meta(name), spec=spec, opts=opts)


def service(name: str, port: int, opts, annotations: dict | None = None) -> k8s.core.v1.Service:
    return k8s.core.v1.Service(name, metadata=_meta(name, annotations=annotations or {}), spec={
        "type": "ClusterIP", "selector": {"app": name}, "ports": [{"port": port, "target_port": port}]}, opts=opts)


def custom(kind: str, api_version: str, name: str, spec: dict, opts) -> k8s.apiextensions.CustomResource:
    return k8s.apiextensions.CustomResource(name, api_version=api_version, kind=kind,
                                            metadata={"name": name, "namespace": NAMESPACE}, spec=spec, opts=opts)


def network_policies(opts):
    """Only the load balancer may reach frontend and api; only api may reach rag; only rag may reach chromadb."""
    def policy(name, app, sources):
        return k8s.networking.v1.NetworkPolicy(name, metadata={"name": name, "namespace": NAMESPACE}, spec={
            "pod_selector": {"match_labels": {"app": app}} if app else {}, "policy_types": ["Ingress"],
            "ingress": [{"from": sources}] if sources is not None else []}, opts=opts)
    lb = [{"ip_block": {"cidr": c}} for c in GOOGLE_LB_RANGES]
    return [policy("default-deny", None, None),
            policy("allow-frontend", "frontend", lb),
            policy("allow-api", "api", lb + [{"pod_selector": {"match_labels": {"app": "frontend"}}}]),
            policy("allow-rag", "rag", [{"pod_selector": {"match_labels": {"app": "api"}}}]),
            policy("allow-chromadb", "chromadb", [{"pod_selector": {"match_labels": {"app": "rag"}}}])]


def application(s: Settings, provider, ip, depends_on=()):
    ns = k8s.core.v1.Namespace("namespace", metadata={"name": NAMESPACE}, opts=pulumi.ResourceOptions(
        provider=provider, depends_on=list(depends_on)))
    in_ns = pulumi.ResourceOptions(provider=provider, depends_on=[ns])

    for ksa, gsa in (("api", "bp-api"), ("rag", "bp-rag")):
        k8s.core.v1.ServiceAccount(f"sa-{ksa}", metadata={
            "name": ksa, "namespace": NAMESPACE, "annotations": {"iam.gke.io/gcp-service-account": s.gsa(gsa)}},
            opts=in_ns)
    data = {"DATABASE_URL": secret_value("betterpaws-db-url")}
    if s.auth_mode == "google":
        data["SESSION_SECRET"] = secret_value("betterpaws-session-key")
    secret = k8s.core.v1.Secret("app-secrets", metadata={"name": "app-secrets", "namespace": NAMESPACE},
                                string_data=data, opts=in_ns)
    network_policies(in_ns)

    # chromadb: exactly one replica; the collection is part of the image, so a replaced pod starts complete
    deployment("chromadb", {"automount_service_account_token": False, "containers": [{
        "name": "chromadb", "image": s.image("chroma"), "ports": [{"container_port": 8000}],
        "env": _env({"ANONYMIZED_TELEMETRY": "FALSE"}),
        "readiness_probe": {"tcp_socket": {"port": 8000}, "period_seconds": 10},
        "resources": _resources("500m", "1Gi")}]}, 1, in_ns)
    service("chromadb", 8000, in_ns)

    deployment("rag", {"service_account_name": "rag", "containers": [{
        "name": "rag", "image": s.image("rag"), "ports": [{"container_port": 8002}], "env": rag_env(s),
        # RAG_WARMUP=sync loads the embedding, rerank and scope models before /health answers
        "startup_probe": _http_probe("/health", 8002, failure_threshold=60),
        "readiness_probe": _http_probe("/health", 8002),
        "resources": _resources("2", "2Gi")}]}, s.replicas["rag"], in_ns)
    service("rag", 8002, in_ns)

    # the schema gate: one Job per image tag, which must succeed before the api rolls out
    db_job = k8s.batch.v1.Job("db-job", metadata=_meta(f"db-{s.db_job}-{s.image_tag}"[:63].rstrip("-")), spec={
        "backoff_limit": 0, "template": {"metadata": {"labels": {"app": "db-job"}},
                                         "spec": api_pod(s, DB_JOBS[s.db_job], restart_policy="Never")}},
        opts=pulumi.ResourceOptions(provider=provider, depends_on=[ns, secret]))

    deployment("api", api_pod(s), s.replicas["api"],
               pulumi.ResourceOptions(provider=provider, depends_on=[ns, secret, db_job]), behind_lb=True)
    custom("BackendConfig", "cloud.google.com/v1", "api", {
        "timeoutSec": 300,              # Ask and report calls can take minutes; the load balancer default is 30 s
        "healthCheck": {"type": "HTTP", "requestPath": "/health", "port": 8000}}, in_ns)
    service("api", 8000, in_ns, annotations={"cloud.google.com/backend-config": json.dumps({"default": "api"}),
                                             "cloud.google.com/neg": json.dumps({"ingress": True})})

    deployment("frontend", {"automount_service_account_token": False, "containers": [{
        "name": "frontend", "image": s.image("frontend"), "ports": [{"container_port": 8080}], "lifecycle": LB_DRAIN,
        # the Ingress sends /api/ straight to the api; these keep nginx's own /api/ proxy working too. nginx looks
        # up the resolver's name once at start (through the pod's DNS) and ignores search domains, hence full names.
        "env": _env({"API_URL": f"http://api.{NAMESPACE}.svc.cluster.local:8000",
                     "DNS_RESOLVER": "kube-dns.kube-system.svc.cluster.local"}),
        "readiness_probe": _http_probe("/", 8080),
        "resources": _resources("250m", "256Mi")}]}, s.replicas["frontend"], in_ns, behind_lb=True)
    service("frontend", 8080, in_ns, annotations={"cloud.google.com/neg": json.dumps({"ingress": True})})

    host = ip.address.apply(lambda a: f"{a}.sslip.io")
    custom("ManagedCertificate", "networking.gke.io/v1", "betterpaws-cert", {"domains": [host]}, in_ns)
    certs = ["betterpaws-cert"]
    if s.domain:   # a separate certificate: changing the domains of an existing one would re-issue it, with a gap
        custom("ManagedCertificate", "networking.gke.io/v1", "betterpaws-cert-domain", {"domains": [s.domain]}, in_ns)
        certs.append("betterpaws-cert-domain")
    custom("FrontendConfig", "networking.gke.io/v1beta1", "betterpaws-redirect",
           {"redirectToHttps": {"enabled": True}}, in_ns)
    k8s.networking.v1.Ingress("ingress", metadata={"name": "betterpaws", "namespace": NAMESPACE, "annotations": {
        "kubernetes.io/ingress.class": "gce",
        "kubernetes.io/ingress.global-static-ip-name": ip.name,
        "networking.gke.io/managed-certificates": ",".join(certs),
        "networking.gke.io/v1beta1.FrontendConfig": "betterpaws-redirect"}}, spec={"rules": [{"http": {"paths": [
            {"path": "/api", "path_type": "Prefix", "backend": {"service": {"name": "api", "port": {"number": 8000}}}},
            # liveness and readiness (database + schema), for the uptime checks in setup_monitoring.py
            {"path": "/health", "path_type": "Prefix", "backend": {"service": {"name": "api", "port": {"number": 8000}}}},
            # FastAPI's interactive documentation (Swagger UI) and the schema it reads
            {"path": "/docs", "path_type": "Prefix", "backend": {"service": {"name": "api", "port": {"number": 8000}}}},
            {"path": "/openapi.json", "path_type": "Exact",
             "backend": {"service": {"name": "api", "port": {"number": 8000}}}},
            {"path": "/", "path_type": "Prefix", "backend": {"service": {"name": "frontend", "port": {"number": 8080}}}},
        ]}}]}, opts=in_ns)
    return host.apply(lambda h: public_host(s, h))


def public_host(s: Settings, sslip_host: str) -> str:
    """The address people use, and that k8s.sh smoke and the CD job test: the domain, if there is one."""
    return s.domain or sslip_host


def deploy(s: Settings):
    cluster, ip, provider = google_cloud(s)
    host = application(s, provider, ip, depends_on=[cluster])
    pulumi.export("url", host.apply(lambda h: f"https://{h}"))   # the public address; k8s.sh smoke tests it
    pulumi.export("ip", ip.address)
    pulumi.export("cluster", cluster.name)
    pulumi.export("kubectl", pulumi.Output.concat(
        "gcloud container clusters get-credentials ", cluster.name, f" --region {s.region} --project {s.project}"))
    pulumi.export("image_tag", s.image_tag)
