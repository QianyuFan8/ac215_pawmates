"""The Kubernetes deployment (k8s/infra.py), run against Pulumi's mock engine: no cloud calls, no cluster.

Every resource the program would create is captured with its inputs, so these tests check what `pulumi up`
would ask Google Cloud and Kubernetes for: images, identities, the database sidecar, secrets, network
policies, the Ingress and the schema gate.
"""
import json
import sys
from pathlib import Path

import pulumi
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "k8s"))

CREATED: dict[tuple[str, str], dict] = {}     # (short type, resource name) -> inputs
CALLS: list[str] = []
DB_URL = "postgresql://u:p@/betterpaws?host=/cloudsql/proj:us-central1:betterpaws-pg"


class Mocks(pulumi.runtime.Mocks):
    def new_resource(self, args):
        outputs = dict(args.inputs)
        if args.typ == "gcp:compute/globalAddress:GlobalAddress":
            outputs["address"] = "34.120.0.7"
        if args.typ == "gcp:container/cluster:Cluster":
            outputs.update(endpoint="10.0.0.1", masterAuth={"clusterCaCertificate": "Q0E="})
        CREATED[(args.typ.rsplit(":", 1)[-1], args.name)] = args.inputs
        return [f"{args.name}-id", outputs]

    def call(self, args):
        CALLS.append(args.token)
        if args.token == "gcp:secretmanager/getSecretVersion:getSecretVersion":
            return {"secretData": DB_URL if args.args["secret"] == "betterpaws-db-url" else "session-key"}
        return {}


pulumi.runtime.set_mocks(Mocks(), project="betterpaws-k8s", stack="test", preview=False)

import infra  # noqa: E402  (after the mocks, as Pulumi requires)

S = infra.Settings(project="proj", region="us-central1", image_tag="abc1234",
                   google_client_id="client.apps.googleusercontent.com")


def _deploy(settings=S):
    """Run the program and wait until the mock engine has every resource, then hand back what was created."""
    CREATED.clear()
    CALLS.clear()

    @pulumi.runtime.test
    def run():
        infra.deploy(settings)
    run()
    return dict(CREATED)


@pytest.fixture(scope="module")
def created():
    return _deploy()


def _secret(value):
    """Unwrap a value Pulumi marked secret (kept encrypted in the state), failing if it was not marked."""
    assert isinstance(value, dict) and value.get(pulumi.runtime.rpc._special_sig_key) == pulumi.runtime.rpc._special_secret_sig
    return value["value"]


def _container(pod, name):
    return next(c for c in pod["containers"] + pod.get("initContainers", []) if c["name"] == name)


# ---------------------------------------------------------------- settings
def test_settings_reject_values_that_would_deploy_something_else():
    with pytest.raises(ValueError, match="dbJob"):
        infra.Settings(project="p", region="r", image_tag="t", db_job="drop", google_client_id="x")
    with pytest.raises(ValueError, match="authMode"):
        infra.Settings(project="p", region="r", image_tag="t", auth_mode="open")
    with pytest.raises(ValueError, match="googleClientId"):
        infra.Settings(project="p", region="r", image_tag="t")
    demo = infra.Settings(project="p", region="r", image_tag="t", auth_mode="demo")
    assert demo.image("api") == "r-docker.pkg.dev/p/betterpaws/api:t"
    assert demo.cloudsql == "p:r:betterpaws-pg" and demo.bucket == "p-betterpaws"


def test_settings_come_from_the_stack_config():
    for key, value in {"gcp:project": "proj", "gcp:region": "us-central1", "betterpaws-k8s:imageTag": "abc1234",
              "betterpaws-k8s:googleClientId": "cid", "betterpaws-k8s:replicas": '{"api": 3}'}.items():
        pulumi.runtime.set_config(key, value)
    s = infra.settings_from_config()
    assert (s.project, s.region, s.image_tag, s.auth_mode, s.db_job) == ("proj", "us-central1", "abc1234", "google", "check")
    assert s.replicas == {"frontend": 1, "api": 3, "rag": 1}


def test_api_and_rag_settings_match_cloud_run():
    env = {e["name"]: e for e in infra.api_env(S)}
    assert env["RAG_URL"]["value"] == "http://rag.betterpaws.svc.cluster.local:8002"     # http: no ID token needed
    assert env["LLM_API_KEY"]["value"] == "adc" and env["STORAGE_BACKEND"]["value"] == "gcs"
    assert env["DATABASE_URL"]["value_from"]["secret_key_ref"] == {"name": "app-secrets", "key": "DATABASE_URL"}
    assert "SESSION_SECRET" in env
    demo = {e["name"] for e in infra.api_env(infra.Settings(project="p", region="r", image_tag="t", auth_mode="demo"))}
    assert "SESSION_SECRET" not in demo
    rag = {e["name"]: e["value"] for e in infra.rag_env(S)}
    assert rag["CHROMA_URL"] == "http://chromadb.betterpaws.svc.cluster.local:8000"
    assert rag["SCOPE_MODE"] == "hybrid" and rag["SCOPE_REQUIRED"] == "1"


def test_kubeconfig_uses_the_gcloud_plugin_not_a_stored_credential():
    cfg = json.loads(infra.kubeconfig("betterpaws", "10.0.0.1", "Q0E="))
    user = cfg["users"][0]["user"]
    assert user["exec"]["command"] == "gke-gcloud-auth-plugin" and "token" not in user
    assert cfg["clusters"][0]["cluster"]["server"] == "https://10.0.0.1"


# ---------------------------------------------------------------- the whole program
def test_autopilot_cluster_static_ip_and_workload_identity(created):
    cluster = created[("Cluster", "betterpaws")]
    assert cluster["enableAutopilot"] is True and cluster["location"] == "us-central1"
    assert cluster["deletionProtection"] is False                     # `pulumi destroy` can clean up
    assert created[("Service", "container-api")]["service"] == "container.googleapis.com"
    assert created[("GlobalAddress", "betterpaws-ip")]["name"] == "betterpaws-ip"
    wi = created[("IAMMember", "workload-identity-api")]
    assert wi["role"] == "roles/iam.workloadIdentityUser"
    assert wi["member"] == "serviceAccount:proj.svc.id.goog[betterpaws/api]"
    assert wi["serviceAccountId"] == "projects/proj/serviceAccounts/bp-api@proj.iam.gserviceaccount.com"
    rag_ksa = created[("ServiceAccount", "sa-rag")]["metadata"]
    assert rag_ksa["name"] == "rag"
    assert rag_ksa["annotations"] == {"iam.gke.io/gcp-service-account": "bp-rag@proj.iam.gserviceaccount.com"}


def test_every_service_runs_the_tagged_image_in_the_namespace(created):
    for name, image in (("api", "api"), ("rag", "rag"), ("frontend", "frontend"), ("chromadb", "chroma")):
        dep = created[("Deployment", name)]
        assert dep["metadata"]["namespace"] == "betterpaws"
        pod = dep["spec"]["template"]["spec"]
        assert _container(pod, name)["image"] == f"us-central1-docker.pkg.dev/proj/betterpaws/{image}:abc1234"
    assert created[("Deployment", "chromadb")]["spec"]["replicas"] == 1
    assert created[("Deployment", "chromadb")]["spec"]["template"]["spec"]["automountServiceAccountToken"] is False
    assert created[("Service", "rag")]["spec"]["type"] == "ClusterIP"


def test_api_reaches_cloud_sql_through_the_proxy_sidecar(created):
    pod = created[("Deployment", "api")]["spec"]["template"]["spec"]
    proxy = _container(pod, "cloud-sql-proxy")
    assert proxy["restartPolicy"] == "Always"                           # a native sidecar
    assert "--unix-socket=/cloudsql" in proxy["args"] and "proj:us-central1:betterpaws-pg" in proxy["args"]
    api = _container(pod, "api")
    assert {"name": "cloudsql", "mountPath": "/cloudsql"} in api["volumeMounts"]
    assert api["readinessProbe"]["httpGet"]["path"] == "/health/ready"
    assert pod["serviceAccountName"] == "api"


def test_secrets_come_from_secret_manager(created):
    assert set(_secret(created[("Secret", "app-secrets")]["stringData"])) == {"DATABASE_URL", "SESSION_SECRET"}


def test_network_policies_keep_rag_and_chromadb_private(created):
    deny = created[("NetworkPolicy", "default-deny")]["spec"]
    assert deny["podSelector"] == {} and not deny.get("ingress")
    sources = {name: created[("NetworkPolicy", name)]["spec"]["ingress"][0]["from"]
               for name in ("allow-frontend", "allow-api", "allow-rag", "allow-chromadb")}
    assert sources["allow-rag"] == [{"podSelector": {"matchLabels": {"app": "api"}}}]
    assert sources["allow-chromadb"] == [{"podSelector": {"matchLabels": {"app": "rag"}}}]
    assert {"ipBlock": {"cidr": "35.191.0.0/16"}} in sources["allow-frontend"]
    assert {"podSelector": {"matchLabels": {"app": "frontend"}}} in sources["allow-api"]


def test_ingress_serves_https_on_the_static_ip(created):
    ingress = created[("Ingress", "ingress")]
    ann = ingress["metadata"]["annotations"]
    assert ann["kubernetes.io/ingress.global-static-ip-name"] == "betterpaws-ip"
    assert ann["networking.gke.io/managed-certificates"] == "betterpaws-cert"
    assert ann["networking.gke.io/v1beta1.FrontendConfig"] == "betterpaws-redirect"
    paths = {p["path"]: p["backend"]["service"]["name"] for p in ingress["spec"]["rules"][0]["http"]["paths"]}
    assert paths == {"/api": "api", "/health": "api", "/docs": "api", "/openapi.json": "api", "/": "frontend"}
    assert created[("ManagedCertificate", "betterpaws-cert")]["spec"]["domains"] == ["34.120.0.7.sslip.io"]
    assert created[("FrontendConfig", "betterpaws-redirect")]["spec"] == {"redirectToHttps": {"enabled": True}}
    assert created[("BackendConfig", "api")]["spec"]["timeoutSec"] == 300   # Ask and report can take minutes
    assert "cloud.google.com/backend-config" in created[("Service", "api")]["metadata"]["annotations"]


def test_the_schema_check_runs_before_the_api(created):
    job = created[("Job", "db-job")]
    assert job["metadata"]["name"] == "db-check-abc1234"                # a new Job for every image tag
    assert job["spec"]["backoffLimit"] == 0
    pod = job["spec"]["template"]["spec"]
    assert pod["restartPolicy"] == "Never"
    assert _container(pod, "api")["command"] == ["python", "-m", "app.scripts.migrate", "--check"]
    assert _container(pod, "cloud-sql-proxy")["restartPolicy"] == "Always"   # does not keep the Job running


def test_migrations_run_only_when_asked_and_demo_mode_needs_no_session_key():
    created = _deploy(infra.Settings(project="proj", region="us-central1", image_tag="abc1234", auth_mode="demo",
                                     db_job="migrate", replicas={"frontend": 2, "api": 3, "rag": 2}))
    job = created[("Job", "db-job")]
    assert job["metadata"]["name"] == "db-migrate-abc1234"
    assert _container(job["spec"]["template"]["spec"], "api")["command"] == ["python", "-m", "app.scripts.migrate"]
    assert set(_secret(created[("Secret", "app-secrets")]["stringData"])) == {"DATABASE_URL"}
    assert CALLS.count("gcp:secretmanager/getSecretVersion:getSecretVersion") == 1
    assert [created[("Deployment", n)]["spec"]["replicas"] for n in ("frontend", "api", "rag")] == [2, 3, 2]


def test_the_committed_prod_stack_is_valid():
    """Pulumi.prod.yaml, as `pulumi up` reads it: the right project, Google sign-in, and only a schema check."""
    import yaml
    config = yaml.safe_load((Path(__file__).resolve().parents[1] / "k8s" / "Pulumi.prod.yaml").read_text())["config"]
    for key, value in {**config, "betterpaws-k8s:imageTag": "abc1234"}.items():
        pulumi.runtime.set_config(key, json.dumps(value) if isinstance(value, dict) else str(value))
    s = infra.settings_from_config()
    assert (s.project, s.region) == ("ac215-project-509923", "us-central1")
    assert s.auth_mode == "google" and s.google_client_id.endswith(".apps.googleusercontent.com")
    assert s.db_job == "check" and s.replicas == {"frontend": 1, "api": 1, "rag": 1}


def test_pods_behind_the_load_balancer_hand_over_without_a_gap(created):
    """The first CD rollout answered 502: the new frontend pod was marked load-balancer-ready in a zone the load
    balancer could not reach yet, and the old pod was gone 7 s later. api and frontend now overlap and drain."""
    for name in ("api", "frontend"):
        spec = created[("Deployment", name)]["spec"]
        assert spec["minReadySeconds"] == infra.LB_SETTLE_SECONDS >= 60
        assert spec["strategy"]["rollingUpdate"] == {"maxSurge": 1, "maxUnavailable": 0}
        app = _container(spec["template"]["spec"], name)
        assert app["lifecycle"] == {"preStop": {"sleep": {"seconds": infra.LB_DRAIN_SECONDS}}}
    for name in ("rag", "chromadb"):                     # not behind the load balancer
        assert "minReadySeconds" not in created[("Deployment", name)]["spec"]
    job_app = _container(created[("Job", "db-job")]["spec"]["template"]["spec"], "api")
    assert "lifecycle" not in job_app                   # a Job that finishes has nothing to drain


def test_rag_is_pinned_to_the_approved_scope_model():
    approved = {"version": "20261213-abc1234", "sha256": "f" * 64,
                "uri": "gs://proj-models/models/scope/20261213-abc1234/scope_model.json"}
    s = infra.Settings(project="proj", region="us-central1", image_tag="t", auth_mode="demo", scope_model=approved)
    env = {e["name"]: e["value"] for e in infra.rag_env(s)}
    assert env["SCOPE_MODEL_URI"] == approved["uri"] and env["SCOPE_MODEL_SHA256"] == "f" * 64
    assert env["SCOPE_MODEL_VERSION"] == "20261213-abc1234"
    assert "SCOPE_MODEL_URI" not in {e["name"] for e in infra.rag_env(S)}          # none approved: the image copy
    with pytest.raises(ValueError, match="missing"):
        infra.Settings(project="p", region="r", image_tag="t", auth_mode="demo", scope_model={"version": "v"})
    with pytest.raises(ValueError, match="gs://p-models/"):
        infra.Settings(project="p", region="r", image_tag="t", auth_mode="demo",
                       scope_model={**approved, "uri": "gs://someone-else/scope_model.json"})


def test_a_domain_name_gets_its_own_certificate_next_to_sslip():
    """The sslip.io certificate is left alone, so older links keep HTTPS; the domain is the public address."""
    created = _deploy(infra.Settings(project="proj", region="us-central1", image_tag="t", auth_mode="demo",
                                     domain="betterpaws.duckdns.org"))
    ann = created[("Ingress", "ingress")]["metadata"]["annotations"]
    assert ann["networking.gke.io/managed-certificates"] == "betterpaws-cert,betterpaws-cert-domain"
    assert created[("ManagedCertificate", "betterpaws-cert")]["spec"]["domains"] == ["34.120.0.7.sslip.io"]
    assert created[("ManagedCertificate", "betterpaws-cert-domain")]["spec"]["domains"] == ["betterpaws.duckdns.org"]


def test_without_a_domain_there_is_only_the_sslip_certificate(created):
    assert ("ManagedCertificate", "betterpaws-cert-domain") not in created


@pytest.mark.parametrize("bad", ["https://betterpaws.duckdns.org", "BetterPaws.duckdns.org", "localhost",
                                 "betterpaws.duckdns.org/", "-x.example.org"])
def test_the_domain_must_be_a_plain_host_name(bad):
    with pytest.raises(ValueError, match="domain"):
        infra.Settings(project="p", region="r", image_tag="t", auth_mode="demo", domain=bad)


def test_the_public_url_is_the_domain_when_there_is_one():
    """k8s.sh smoke and the CD job test `pulumi stack output url`."""
    with_domain = infra.Settings(project="p", region="r", image_tag="t", auth_mode="demo",
                                 domain="betterpaws.duckdns.org")
    assert infra.public_host(with_domain, "1.2.3.4.sslip.io") == "betterpaws.duckdns.org"
    assert infra.public_host(S, "1.2.3.4.sslip.io") == "1.2.3.4.sslip.io"
