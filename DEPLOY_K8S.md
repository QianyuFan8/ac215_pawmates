# Deploy to Kubernetes (GKE Autopilot, Pulumi)

BetterPaws runs on a GKE Autopilot cluster, created and updated by a Pulumi program:
[`src/deployment/k8s/infra.py`](src/deployment/k8s/infra.py). It uses the same images, the same Cloud SQL
database, the same runtime service accounts and the same Secret Manager secrets as the Cloud Run deployment in
[DEPLOY.md](DEPLOY.md). Only the platform changes.

## Production state (2026-12-13)

| | |
|---|---|
| URL | https://betterpaws.duckdns.org (static IP `betterpaws-ip`, 34.110.197.213; the first address, https://34.110.197.213.sslip.io, still works) |
| Cluster | `betterpaws`, GKE Autopilot, us-central1, Kubernetes 1.36 |
| Images | First deployment: `24d81c7` (main), built on the team VM with `deploy_cloudrun.sh build`. Since then CD builds and deploys every merge to main ([below](#continuous-deployment)); the verified December 13 release was `156c3f5` across all four deployments, with approved scope classifier `20261213-b90bca0` |
| First `up` | 29 resources created in 8 min 34 s. The certificate was Active 16 minutes later. |
| Database | Shared Cloud SQL `betterpaws-pg`. The `db-check-24d81c7` Job reported "up to date" (001–006); 005 and 006 were applied on 2026-12-12 with the Cloud Run update. Backup `1797186668953` was taken before this deployment. |
| Smoke test | [Release run 49214604078](https://github.com/QianyuFan8/ac215_pawmates/actions/runs/49214604078): all 7 checks passed (page, auth config, 401 without sign-in, demo sign-in, me, groups, Ask) |
| Manual scaling | api 1 → 3 pods, ready in 31 s, then back to 1 in 5 s; every public request answered 200 throughout ([below](#scaling-demo-2026-12-13)) |

## What runs where

```
Internet ─► Ingress "betterpaws": static IP betterpaws-ip, HTTPS with a Google-managed certificate
            for betterpaws.duckdns.org and <ip>.sslip.io, HTTP redirected to HTTPS
              ├─ /api/*, /docs, /openapi.json ─► api   Deployment, FastAPI + Cloud SQL Auth Proxy sidecar ─► Cloud SQL betterpaws-pg
              └─ /*     ─► frontend  Deployment, nginx with the web app
             api ─► rag (ClusterIP) ─► chromadb (ClusterIP, 1 replica, knowledge base built into the image)
```

All of it lives in the namespace `betterpaws`.

| Cloud Run (DEPLOY.md) | Kubernetes (this guide) |
|---|---|
| Service identity bp-api, bp-rag | Workload Identity: Kubernetes service accounts `api` and `rag` act as bp-api and bp-rag. There is no JSON key. |
| `--add-cloudsql-instances` | Cloud SQL Auth Proxy as a native sidecar. It serves the same `/cloudsql/<connection>` socket, so the `betterpaws-db-url` secret is unchanged. |
| Private services and Run Invoker | ClusterIP services plus NetworkPolicies: only api reaches rag, only rag reaches chromadb, and only the load balancer reaches frontend and api. |
| `--set-secrets` | A Kubernetes Secret `app-secrets`, filled from Secret Manager at `pulumi up`. Pulumi state holds it encrypted with Cloud KMS. |
| `migrate_check` before `api` | A Job `db-check-<tag>` that the api Deployment waits for. If the database is behind, the update stops and the old pods keep serving. |
| `deploy_cloudrun.sh all` | `k8s.sh up` (`pulumi up`) |

## Step 1: build and push the images

The cluster pulls the same images as Cloud Run, tagged with the git commit. Build them on the team VM:

```bash
bash src/deployment/deploy_cloudrun.sh build
```

## Step 2: one-time setup (project owner)

Open the deployment container. It holds pulumi, kubectl, gcloud and the GKE auth plugin:

```bash
docker compose --profile deploy run --rm deployment
```

Inside it, sign in. The second login gives Pulumi Application Default Credentials, kept in your
`~/.config/gcloud` outside the repository:

```bash
gcloud auth login
```

```bash
gcloud auth application-default login
```

Then run the setup:

```bash
bash src/deployment/k8s/k8s.sh setup
```

`setup` does four things, and is safe to re-run:

1. Enables the Kubernetes Engine, Compute, Cloud KMS and Storage APIs.
2. Creates the state bucket `gs://ac215-project-509923-pulumi-state`, versioned and private.
3. Creates the KMS key `pulumi/state` that encrypts secrets in the state.
4. Creates the `prod` stack. Its settings are in [`Pulumi.prod.yaml`](src/deployment/k8s/Pulumi.prod.yaml).

## Step 3: deploy

Preview first. It changes nothing:

```bash
bash src/deployment/k8s/k8s.sh preview
```

Then deploy:

```bash
bash src/deployment/k8s/k8s.sh up
```

The first `up` takes about 15 minutes. Most of that is the cluster.

The `up` output ends with `url:`, the public address. Without a domain name it is `https://<ip>.sslip.io`:
sslip.io is a public DNS name that resolves to the IP inside it, so the app gets a real hostname and a real
certificate with no domain of our own. Production has one, see [Domain name](#domain-name) below.

Google provisions the certificate only after the load balancer exists. It can take up to an hour; until then
HTTPS fails. Watch it with:

```bash
bash src/deployment/k8s/k8s.sh status
```

The certificate is ready when `status` shows `certificate: Active`.

Then run the smoke test:

```bash
bash src/deployment/k8s/k8s.sh smoke
```

### Sign in with Google: add the new origin (one time, in the console)

The OAuth web client only accepts origins listed on it.

1. Open APIs & Services → Credentials → "betterpaws-web".
2. Under Authorized JavaScript origins, add the `url` that `up` printed (production: `https://betterpaws.duckdns.org`; `https://<ip>.sslip.io` is there too).
3. Save. It takes a few minutes to apply.

The Cloud Run origins stay on the list.

## Domain name

Production is served at **betterpaws.duckdns.org**, a free [DuckDNS](https://www.duckdns.org) name whose A record
points at the static IP 34.110.197.213. It is set as `domain` in
[`Pulumi.prod.yaml`](src/deployment/k8s/Pulumi.prod.yaml). [`infra.py`](src/deployment/k8s/infra.py) gives it
its own Google-managed certificate (`betterpaws-cert-domain`) next to the sslip.io one (`betterpaws-cert`), and
both are on the Ingress. A separate certificate matters when the name changes: editing the domains of an existing
certificate re-issues it and HTTPS fails until it is Active again, while a new one is issued alongside.

To move to another name (for example a domain of your own):

1. Point its A record at the static IP (`dig +short <name>` must print 34.110.197.213).
2. Set `domain` in `Pulumi.prod.yaml` and merge; CD runs `pulumi up`. The certificate takes 15-60 minutes
   (`k8s.sh status`); until then the new name has no HTTPS. CD's smoke test uses the new name, so merge this
   only once the DNS record exists, or expect the first smoke test to fail until the certificate is Active.
3. Add `https://<name>` to the OAuth client's Authorized JavaScript origins (above).
4. Run `python3 src/deployment/setup_monitoring.py` to move the uptime checks.

## Database: migrations are deliberate

`up` only checks the schema (`dbJob: check`). If the code needs migrations that the database does not have, the
`db-check-<tag>` Job fails. Pulumi then stops before it touches the api, so the old pods keep serving.

Back up first; [DEPLOY.md → Back up first](DEPLOY.md#back-up-first-project-owner-only) has the steps. Then apply the
migrations:

```bash
bash src/deployment/k8s/k8s.sh migrate
```

`migrate` runs `pulumi up` with `dbJob: migrate`. That Job applies the migrations, then the api rolls out.

If a retry encounters an immutable Job template, remove the failed `db-check-<tag>` Job before retrying. The
deployment script refreshes the schema Job's Pulumi state before applying the update, so it can recreate the Job.

On a fresh database, `seed` creates the schema and the demo households.

Cloud Run and the cluster share one database. Migrations must stay additive (new tables, new nullable columns),
so the code on the other platform keeps working.

### Set the shared demo passwords

After the migrations and seeded cases 01, 11 and 12 are present, provision the three shared caregivers from the API deployment if they do not already have passwords. Migration 008 assigns email aliases to existing credentials and preserves their passwords.

```bash
kubectl -n betterpaws exec -it deployment/api -c api -- python -m app.scripts.provision_demo
```

Enter the [shared demo passwords from the README](README.md#sign-in-and-choose-a-pet) interactively. Visitors use those credentials in the regular sign-in form. Set the GitHub Actions secret `BETTERPAWS_DEMO_PASSWORD` to Rita's password for authenticated deployment smoke checks.

## Manual scaling

Autopilot sizes the nodes to fit the pods. To change the number of pods for a deployment:

```bash
bash src/deployment/k8s/k8s.sh scale api 3
```

This runs `kubectl scale`, waits until the 3 pods are ready, and lists them with their nodes. Scale back the same
way:

```bash
bash src/deployment/k8s/k8s.sh scale api 1
```

`kubectl scale` is a manual, temporary change. The next `up` puts back the replica counts from `Pulumi.prod.yaml`.
To change them for good, edit `replicas` in that file.

Do not scale chromadb. It runs exactly one replica, because the collection lives in that one pod.

For plain kubectl, `k8s.sh credentials` sets it up:

```bash
kubectl -n betterpaws get pods -o wide
```

### Scaling demo (2026-12-13)

The full terminal output is in [`docs/k8s/`](docs/k8s/):

1. [Before](docs/k8s/scaling_0_before.txt): api 1/1, on 3 Autopilot nodes.
2. [Scale to 3](docs/k8s/scaling_1_up_to_3.txt): `kubectl scale deployment/api --replicas=3`.
   * All 3 pods were ready in 31 s, on the existing nodes, so no new node was needed.
   * All 3 pod IPs appear in the api Service's endpoints, so the load balancer sends traffic to each of them.
   * 12 requests to the public URL all answered 200.
   * In the console: [Workloads](docs/screenshots/26_k8s_workloads.png) shows api 3/3, and
     [the api's managed pods](docs/screenshots/25_k8s_api_3_pods.png) shows the original pod plus two created at
     19:07 UTC (2:07 PM EST).
3. [Back to 1](docs/k8s/scaling_2_back_to_1.txt): `--replicas=1`. The rollout finished in 5 s, and the original pod
   kept serving. 12 more public requests all answered 200.

## Continuous deployment

Every merge to `main` deploys itself. The `deploy` job in [`ci.yml`](.github/workflows/ci.yml) runs after lint,
test, db-tests, e2e and retrain have all passed. retrain only does work when the scope classifier's data or code
changed ([src/model-training/README.md → Automatic retraining](src/model-training/README.md#automatic-retraining-milestone-5)).
If a new classifier version was approved, this deployment pins rag to it:

1. **Anything to deploy?** If the merge changed nothing under `src/`, `db/`, `data/` or `knowledge_base/` (for
   example docs only), the job stops here and says so on the run page.
2. **Sign in to Google Cloud without a key.** GitHub gives the job a short-lived OIDC token, and Workload Identity
   Federation exchanges it for a one-hour token of the service account `bp-deployer`. The provider accepts only this
   repository (by its numeric id) and only `refs/heads/main`. A pull request cannot deploy, even one that edits the
   workflow.
3. **Build and push** the images, tagged with the first 7 characters of the commit (`deploy_cloudrun.sh build`).
4. **`k8s.sh up`.** The `db-check-<tag>` Job runs first, then every Deployment gets a rolling update.
5. **`k8s.sh smoke`** against the public URL. The job fails if any check fails.

**No gap during a rollout.** On the first CD run, the public page answered 502 for about a minute. The new
frontend pod had landed in a zone the load balancer could not reach yet, and the old pod was already gone. Now:

* a new api or frontend pod must stay ready for 90 s (`minReadySeconds`) before the old one is removed;
* a pod being removed keeps serving for 20 s (`preStop` sleep) while the load balancer drains it;
* `k8s.sh smoke` retries a 5xx (or no answer) for up to 3 minutes. Any other wrong status fails at once.

Runs on `main` are never cancelled, and two deployments never overlap (`concurrency: deploy-production`). Pull
requests run the four test jobs once per push. A newer push cancels the older run, and nothing is deployed.

The run page shows the deployment under the `production` environment, with its URL. To redeploy without a code
change, go to Actions → ci → **Run workflow** on `main`.

### What CD does not do

* **Migrate the database.** If the new code needs a migration, the `db-check` Job fails. Pulumi then stops before
  it touches the api, so the old pods keep serving and the run fails. A person backs up, runs `k8s.sh migrate`, and
  re-runs the workflow.
* **Change the cluster, the static IP or the Workload Identity bindings.** `bp-deployer` can only manage objects
  inside the cluster, so a change to those fails with a permission error. A project owner applies it by hand with
  `k8s.sh up`.
* **Deploy Cloud Run.** That is still manual ([DEPLOY.md](DEPLOY.md)).

### One-time setup (project owner)

[`setup_cd.sh`](src/deployment/k8s/setup_cd.sh) creates the identity side. It is safe to re-run:

```bash
bash src/deployment/k8s/setup_cd.sh
```

It creates the pool `github`, the provider `github-actions`, the service account `bp-deployer`, and these roles:

| Role | On | Why |
|---|---|---|
| `artifactregistry.writer` | repository `betterpaws` | push the images |
| `storage.objectAdmin` | bucket `…-pulumi-state` | read and write the Pulumi state |
| `cloudkms.cryptoKeyEncrypterDecrypter` | key `pulumi/state` | the secrets in the state |
| `secretmanager.secretAccessor` + `secretmanager.viewer` | the two app secrets | read the latest version (metadata, then value) and copy it into the Kubernetes Secret |
| `container.developer` | project | create and update objects inside the cluster |
| `serviceusage.serviceUsageConsumer` | project | call Google APIs as this project |

No secret goes into GitHub. The workflow names the provider and the service account, and neither is a secret.

## Redeploy by hand

Build and push the images (step 1), then run `k8s.sh up`. Pulumi updates only what changed. A new image tag
means a new `db-check-<tag>` Job and a rolling update of each Deployment. The readiness probe keeps a new api pod
out of the load balancer until the database is reachable and the schema matches.

## Rollback

Set the old tag and redeploy. Images stay in Artifact Registry.

```bash
TAG=<old tag> bash src/deployment/k8s/k8s.sh up
```

## Configuration reference

The settings are in [`Pulumi.prod.yaml`](src/deployment/k8s/Pulumi.prod.yaml):

| Key | Meaning |
|---|---|
| `gcp:project`, `gcp:region` | ac215-project-509923, us-central1 |
| `imageTag` | Images to run. `k8s.sh` sets it to the git commit (or `TAG`). |
| `authMode` | `google` (Sign in with Google) or `demo` (anyone picks a demo caregiver). |
| `googleClientId` | The OAuth web client. Not a secret. |
| `demoLogin` | `1`/`0`: enable or disable password sign-in for the three shared demo accounts. |
| `dbJob` | `check`, `migrate` or `seed`. `k8s.sh` sets it per step. |
| `replicas` | Pod counts for frontend, api and rag. |

The application settings (models, RAG mode, storage, speech) are the same as on Cloud Run. They are set in
`api_env` and `rag_env` in `infra.py`.

## Tests

[`src/deployment/tests/test_k8s_infra.py`](src/deployment/tests/test_k8s_infra.py) runs the program on Pulumi's mock
engine. It creates nothing: it records every resource and checks it. It covers:

* the Autopilot cluster and Workload Identity;
* the image tags and the Auth Proxy sidecar;
* secrets coming from Secret Manager, marked secret;
* the NetworkPolicies;
* the Ingress, the certificate and the HTTPS redirect;
* the per-tag schema Job.

It runs in CI with the other deployment tests.

## Monitoring

[`setup_monitoring.py`](src/deployment/setup_monitoring.py) creates or updates the monitoring for this
deployment. Run it once after the first `up`, from a machine with gcloud signed in as a project owner (the team
VM, or the deployment container):

```bash
python3 src/deployment/setup_monitoring.py --dry-run     # print what it would send
python3 src/deployment/setup_monitoring.py               # apply; add --email you@example.com for alert emails
```

| | |
|---|---|
| Log-based metrics | Ask latency, Gemini and rerank time, agent decisions, Gemini fallbacks, application errors. Counted only from the pods' structured lines (`jsonPayload.service` = `bp-api` / `bp-rag`): GKE files plain stderr text as ERROR, so startup warnings would otherwise count as errors. |
| Uptime checks | `/health`, `/health/ready` and `/` on the public address. The Ingress sends `/health*` to api; those two checks also require `"ok":true` in the body, so the web app's page cannot pass for the API. |
| Alerts | service down, database or schema unavailable, API 5xx at the load balancer, Ask p95 > 15 s, Gemini fallbacks, application errors, a container restarting more than once in 10 minutes. Each has a runbook in its description. |
| Dashboard | "BetterPaws production": API traffic and latency at the load balancer, the Ask charts, agent decisions, errors, running containers, CPU and memory per container, Cloud SQL CPU. |

The address defaults to `domain` in [`Pulumi.prod.yaml`](src/deployment/k8s/Pulumi.prod.yaml) (else
`<static IP>.sslip.io`). After changing the domain, run it again: an uptime check's address cannot be edited, so
it creates checks on the new name, moves the alerts to them and then deletes the old ones. The first run on GKE does the same for the Cloud Run checks of
Milestone 4.

## Known limitations

* **The address depends on a free DNS service.** betterpaws.duckdns.org is a DuckDNS name. If DuckDNS is down,
  the name does not resolve and Google cannot renew its certificate; the sslip.io address is a fallback with
  the same dependency on sslip.io.
* **Shared database.** As above, migrations must stay additive while both platforms run.

## Cost and cleanup

Autopilot bills the pods' resource requests: about 3.9 vCPU and 4.4 GiB with one replica each (Autopilot may round them up). On top of that
come the load balancer and the static IP. Cloud SQL is billed already.

Delete it all when it is not needed:

```bash
bash src/deployment/k8s/k8s.sh destroy
```

`destroy` asks first. It removes the cluster, the IP and the Ingress. Cloud SQL, the buckets, the images and the
secrets stay.
