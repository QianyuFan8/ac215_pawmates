# BetterPaws

**One health record for your cat, shared with everyone who cares for them.**

BetterPaws helps owners, family members and pet sitters coordinate care for cats with chronic conditions. Caregivers record observations by voice or text, attach photos, and reconcile overlapping or conflicting notes into a shared health history. Evidence-linked visit reports help caregivers prepare for veterinary appointments. A retrieval-augmented assistant answers general care questions using curated veterinary resources, while support groups and personalized pet care news help caregivers stay connected and informed.

**[Open BetterPaws](https://betterpaws.duckdns.org/)** · [Blog post](https://harvard-iacs.github.io/AC215-Projects/projects/ac215-fall-2026/betterpaws/) · [Demo video](https://www.youtube.com/watch?v=Y2q0uw8nhjY) · [API documentation](https://betterpaws.duckdns.org/docs) · [Privacy policy](https://betterpaws.duckdns.org/privacy.html) · [Terms of service](https://betterpaws.duckdns.org/terms.html)

<a href="https://betterpaws.duckdns.org/"><img src="docs/qr_betterpaws.png" width="150" alt="QR code for the live BetterPaws application"></a>

The public application is hosted on Google Kubernetes Engine (GKE Autopilot). Scan the QR code to open it on a phone, or visit the same URL from a desktop.

## Features

| Feature             | What it does                                                                                                                                                     |
| ------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Shared care         | Multiple pets per account, multiple caregivers per pet, owner/editor/viewer permissions, invitation codes and care plans.                                        |
| Record & Confirm    | Voice or typed notes, photo attachments, structured event extraction, confirmation, correction, clarification and conflict resolution.                           |
| Saved records       | Date-grouped observations, version history, caregiver attribution, original evidence and uncertainty indicators.                                                 |
| Visit reports       | Date-range reports with counted observations, evidence-grounded summaries, unresolved items and downloadable PDFs.                                               |
| Ask BetterPaws      | Cat-care questions answered from curated sources with numbered citations, personalized with the selected pet's record, saved conversations and safety screening. |
| Groups & Newsletter | Condition-based support group recommendations, group discussions and local pet-related news.                                                                     |

BetterPaws supports care coordination and general information. It is not a diagnostic tool or a replacement for a veterinarian.

## Application showcase

### Desktop

<table>
  <tr>
    <td align="center">Public landing page</td>
    <td align="center">Shared care dashboard</td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/final/desktop_landing.png" width="100%" alt="Public landing page"></td>
    <td><img src="docs/screenshots/final/desktop_home.png" width="100%" alt="Shared care dashboard"></td>
  </tr>
  <tr>
    <td align="center">Record &amp; Confirm</td>
    <td align="center">Visit report</td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/final/desktop_record.png" width="100%" alt="Recording and saved records"></td>
    <td><img src="docs/screenshots/final/desktop_report.png" width="100%" alt="Visit report"></td>
  </tr>
  <tr>
    <td align="center">Ask BetterPaws</td>
    <td align="center">Support groups</td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/final/desktop_ask.png" width="100%" alt="AI assistant"></td>
    <td><img src="docs/screenshots/final/desktop_groups.png" width="100%" alt="Support groups"></td>
  </tr>
</table>

### Mobile

<p align="center">
  <img src="docs/screenshots/final/mobile_landing.png" width="19.5%" alt="Mobile Landing">
  <img src="docs/screenshots/final/mobile_home.png" width="19.5%" alt="Mobile Home">
  <img src="docs/screenshots/final/mobile_record.png" width="19.5%" alt="Mobile Record">
  <img src="docs/screenshots/final/mobile_report.png" width="19.5%" alt="Mobile Report">
  <img src="docs/screenshots/final/mobile_ask.png" width="19.5%" alt="Mobile Ask">
</p>

<p align="center">
  <em>Landing · Home · Record & Confirm · Visit Report · Ask BetterPaws</em>
</p>

The frontend shares one set of components, handlers and application state across screen sizes. Phones use bottom navigation, and desktops use a labelled sidebar (1024 px and above). Wider layouts expose related information side by side, and resizing or refreshing preserves the current page and session. Signing in, or switching to another demo caregiver, always opens Home with that caregiver's own first pet, so no screen, pet, conversation or typed text carries over between accounts. On desktop, Record shows the calendar and **Saved records** to the right of the recorder and pending confirmations, and Groups places discovery on the left with your groups and the open discussion on the right. Phones stack these sections. Select a calendar date to see its records, or open **Saved records** for the full history.

## Prerequisites and setup

For local use, install Git and Docker with Compose v2. Allow sufficient disk space for the container images and embedding models. The first build downloads dependencies and may take longer than later starts. Cloud credentials are not required for the default offline mode.

```bash
git clone -b main https://github.com/QianyuFan8/ac215_pawmates.git betterpaws
cd betterpaws
docker compose up -d
docker compose ps -a
```

Open **http://localhost:8080** once the data and seed jobs complete successfully and the application services are healthy. The default local configuration starts in development demo mode and uses a local database, local object storage, rule-based extraction and extractive RAG answers. Live speech transcription and Gemini require additional configuration.

| Local service       | Address                    |
| ------------------- | -------------------------- |
| Web app             | http://localhost:8080      |
| FastAPI and OpenAPI | http://localhost:8000/docs |
| RAG                 | http://localhost:8002      |
| PostgreSQL          | localhost:5432             |
| ChromaDB            | http://localhost:8001      |

```bash
docker compose logs -f api rag frontend
docker compose down
```

`docker compose down` preserves local volumes. Adding `-v` deletes the local database, vector index and local storage volumes; use it only when intentionally resetting a disposable development environment.

For optional Google authentication, Gemini, speech transcription and Cloud Storage, see [SETUP.md](SETUP.md) and [`.env.example`](.env.example). Keep local testing isolated from production data. Do not commit private credentials or `.env` files.

## Usage

### Sign in and choose a pet

Sign in with Google or create an account with an email address and password. If you already use Google, you can keep using it or add email and password sign-in to the same account under **Settings → Email and password**. Both methods open the same pets and care records.

#### Shared demo accounts

To browse the seeded cases, enter these shared credentials in the regular email and password form and select **Sign in**.

| Demo caregiver | Email                        | Password                        | Seeded access            |
| -------------- | ---------------------------- | ------------------------------- | ------------------------ |
| Rita           | `demo_rita@betterpaws.com` | `BetterPaws-Shared-Rita-2026` | Owner of Mimi and Pepper |
| Dan            | `demo_dan@betterpaws.com`  | `BetterPaws-Shared-Dan-2026`  | Editor for Pepper        |
| Mia            | `demo_mia@betterpaws.com`  | `BetterPaws-Shared-Mia-2026`  | Viewer for Bramble       |

These accounts and their activity are shared. Keep personal information in your own account. The shared accounts are limited to their seeded cases, and their assigned caregiver access is protected from changes by other demo visitors.

New users can add their own pet or redeem an invitation code. A caregiver's role is assigned per pet, so the same account can be an owner for one pet and a viewer for another.

| Role   | Pet permissions                                                                             |
| ------ | ------------------------------------------------------------------------------------------- |
| Owner  | View and edit records, generate reports, edit the pet profile, and manage caregiver access. |
| Editor | View and contribute observations, and generate reports.                                     |
| Viewer | Read the pet's records and access saved reports.                                            |

### Record and reconcile observations

1. Open **Record** and select the pet.
2. Type a note, for example `She ate about half of her breakfast this morning`, or hold the microphone button if voice is enabled. Attach a photo if helpful.
3. Review the extracted observation and confirm, correct or discard it. Answer any clarification or resolve conflicting observations as appropriate.
4. Review saved records and open caregiver evidence. Confirmed events retain provenance and version history.

Photos accompany the notes as evidence; the extraction model operates on the note text, not the image content.

### Prepare a visit report

Open **Report**, select a date range and generate the report. For the seeded September demonstration, select September 15 to October 1, 2026, to include the sample health history. Preview the report and select Export PDF.

Each original caregiver message has one report-specific citation number, such as `[1]` or `[1, 2]`. The report, preview and PDF share the same mapping. Citations lead to evidence containing the caregiver, timestamp and original words. Unresolved items remain visible, and the summary instructions distinguish a lack of recorded observations from an absence of symptoms. Reports created before the numbered-citation implementation retain their stored original PDFs.

### Ask a care question

Open **Ask** and enter a general question, such as:

* How can I encourage my cat to drink more water?
* What are signs that my cat is in pain?
* What changes should I watch for in a senior cat?

The assistant retrieves relevant care passages, generates a cited response and saves conversations. When a pet is selected, the answer can also use that pet's record: its conditions, the vet's care plan and the latest confirmed observations. For example, "How has her appetite been lately?" is answered with dated entries such as "Mimi's record shows she ate about half her breakfast on September 22". Record facts are attributed and dated, never cited as library sources, and an answer that used the record is marked **Uses Mimi's record**. Only that pet's own record is sent, after the same access check as every other pet screen. It screens requests for diagnosis, medication dosing, treatment changes and emergencies, giving referrals rather than medical instructions; dose questions never see the dose-bearing parts of the record.

Ask is evaluated for retrieval relevance, personalization, citation quality and safety screening. See [docs/ASK_EVALUATION.md](docs/ASK_EVALUATION.md) for benchmark results, evaluation methodology and limitations.

### Support groups and newsletter

Open **Groups** to find recommended communities, search available groups, join a group and participate in its discussion. The **Newsletter** tab (Pet Care News) shows screened pet news for a ZIP code and search area (Near me by default, City & nearby or Statewide): up to three important updates such as recalls, then health and policy updates and local news and events, ranked for the selected pet.

## Architecture

```mermaid
flowchart LR
    U[Caregiver browser] -->|HTTPS| I[GKE Ingress]
    subgraph K[GKE Autopilot: betterpaws namespace]
        I -->|Web assets| F[Frontend: nginx]
        I -->|API and OpenAPI| A[FastAPI + Cloud SQL Auth Proxy]
        A --> R[RAG service + scope guard]
        R --> C[(ChromaDB)]
    end
    A --> D[(Cloud SQL: PostgreSQL)]
    A --> S[(Cloud Storage)]
    A --> T[Speech-to-Text]
    A --> G[Gemini on Vertex AI]
    R --> G
    M[GitHub Actions] --> B[Artifact Registry]
    B --> K
    M -->|Pulumi rollout| K
    M -->|Approved scope model| V[(Versioned model artifacts)]
    V --> R
```

| Component                              | Responsibility                                                                                                     |
| -------------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `frontend-app`                       | Responsive single-page web application and client-side interaction.                                                |
| `api-service`                        | Session authentication, pet permissions, observation processing, reconciliation, reporting and community features. |
| `rag-service`                        | Scope screening, hybrid retrieval, reranking and cited answer generation.                                          |
| `chromadb`                           | Vector index built from curated care sources.                                                                      |
| `data-collector`, `data-processor` | Dataset validation, snapshots, chunking and embedding.                                                             |
| `model-training`, `workflow`       | Classifier training, evaluation, release validation and reproducible Vertex AI workflows.                          |
| `deployment`                         | Container builds, GKE infrastructure, deployment, scaling and monitoring.                                          |

Cloud SQL stores relational application state; Cloud Storage holds media and report objects. Local development uses PostgreSQL, ChromaDB and local storage volumes. Dataset manifests and hashes track input versions. See [docs/DESIGN.md](docs/DESIGN.md) for architecture, data flow and API contracts, and [PIPELINE.md](PIPELINE.md) for reproducibility.

## Machine learning and data workflows

### Retrieval and answer generation

The care library contains curated source summaries with publisher URLs. The data pipeline validates and snapshots the sources, splits them into sections, embeds them using MiniLM and builds a ChromaDB index. The RAG service combines BM25 and dense retrieval using reciprocal rank fusion, reranks candidate passages, checks sufficiency and generates a cited answer using Gemini. When Gemini is unavailable, it uses an extractive fallback.

The four-step Vertex AI RAG pipeline (`collect`, `preprocess`, `index`, `evaluate`) evaluates the exact index it builds. The retrieval gate requires reranked Hit@4 of at least 0.90 and MRR@20 of at least 0.75. This evaluation pipeline does not publish directly to production; the production ChromaDB index is packaged in its image.

See [RAG workflow results](src/workflow/RAG_RESULTS.md) and [workflow instructions](src/workflow/README.md).

### Scope classifier and automated retraining

The scope guard combines deterministic rules and a five-class logistic regression classifier over MiniLM embeddings. The rules remain a safety floor: a model verdict cannot clear a rule-based refusal. Emergency requests receive urgent referral guidance; other restricted requests receive a refusal for the restricted part, with relevant general information where supported. The classifier runs inside the RAG service, and required-model loading failures are handled by failing closed.

GitHub Actions detects changes to the labelled scope data or training code, runs preprocessing, training and evaluation, and checks the candidate model before publishing an approved version. The deployed RAG service loads the approved artifact. Unchanged training inputs skip retraining.

| Validation gate                                                               |      Required threshold |
| ----------------------------------------------------------------------------- | ----------------------: |
| Restricted recall                                                             |                 ≥ 0.90 |
| False refusal                                                                 |                 ≤ 0.05 |
| Restricted recall relative to the reference model on the same validation rows | No more than 0.02 lower |

The held-out challenge and gold sets are reserved for independent evaluation rather than routine selection. The code-change retraining path has been exercised; a fresh-data-triggered run has not yet been demonstrated independently.

Training and evaluation can be reproduced locally with Python 3.11 and `uv`:

```bash
cd src/model-training
WANDB_MODE=offline uv run python train.py
```

For cloud training, dataset governance, recorded results and versioned deployment details, see [model-training instructions](src/model-training/README.md), [final evaluation](src/model-training/FINAL_EVALUATION.md), [dataset governance](data/scope/GOVERNANCE.md) and [Vertex AI training results](src/workflow/RESULTS.md). Gemini itself is consumed as a managed model, not trained by this project.

## Deployment

The primary production platform is GKE Autopilot, managed using Pulumi. Kubernetes runs four deployments (frontend, API, RAG and ChromaDB), an HTTPS ingress, private internal service networking and a database schema-check job. The API connects to managed Cloud SQL through its proxy sidecar. Workload Identity and Secret Manager supply access without committing service account keys.

### Continuous deployment

Pull requests run lint, unit tests, database integration tests, live HTTP API tests against the local container stack, and browser tests. Changes to the scope data or training code trigger the model evaluation gate. On a qualifying merge to `main`, GitHub Actions authenticates to Google Cloud through Workload Identity Federation, builds commit-tagged images, applies the Pulumi deployment, and runs public smoke tests. Documentation-only changes skip application deployment when the deployment filter determines there are no runtime changes.

See [GitHub Actions workflow](.github/workflows/ci.yml) and [the Kubernetes guide](DEPLOY_K8S.md#continuous-deployment).

### Manual deployment and scaling

Authorized operators can follow [DEPLOY_K8S.md](DEPLOY_K8S.md) for one-time project setup, image builds, credentials, preview, rollout, migrations and rollback. The deployment toolbox includes the required cloud utilities. Once the environment and images are prepared, the documented commands are:

```bash
bash src/deployment/k8s/k8s.sh preview
bash src/deployment/k8s/k8s.sh up
bash src/deployment/k8s/k8s.sh smoke
```

To demonstrate manual scaling of the API and return to normal capacity:

```bash
bash src/deployment/k8s/k8s.sh scale api 3
bash src/deployment/k8s/k8s.sh scale api 1
```

These commands require authorized cluster access. Do not scale ChromaDB beyond one replica. The recorded [scaling logs](docs/k8s/) and [three-replica workload screenshot](docs/screenshots/26_k8s_workloads.png) show the scale-up and scale-down demonstration. Migrations are deliberate operations; the normal deployment checks schema compatibility rather than automatically applying them.

### Monitoring

Production monitoring covers uptime, readiness, latency, errors, model fallbacks and pod restarts. See [monitoring and troubleshooting](DEPLOY_K8S.md#monitoring). The earlier Cloud Run environment is a legacy fallback and is not the primary deployment target; its instructions are preserved in [DEPLOY.md](DEPLOY.md).

## Testing

The repository includes Python unit tests, database integration tests, live HTTP API tests, frontend unit tests and Playwright system tests. Responsive tests cover phone and desktop viewports. CI enforces at least 70% line coverage for every Python container.

Running tests directly outside Docker requires Python 3.11 and `uv`. Frontend tests additionally require Node.js 22.

For example, from the repository root:

```bash
cd src/api-service
uv run pytest
```

See [docs/TESTING.md](docs/TESTING.md) for current verified counts, coverage, test commands, uncovered functions and automated-test limitations. CI exercises offline fallbacks; live Google authentication, microphone use and production Gemini require separate verification. The most recent run should be checked in [GitHub Actions](https://github.com/QianyuFan8/ac215_pawmates/actions).

## Known issues and limitations

* **Shared demo state:** Activity saved under the public demo accounts may be visible to other visitors.
* **Community moderation:** Reported group messages are hidden automatically without a dedicated moderation review process.
* **Medical and answer quality:** The assistant is not a veterinarian. The curated library has gaps, and retrieval or generation can produce incomplete or insufficiently relevant responses. The scope guard is evaluated but is not a guarantee against every unsafe answer. It also over-refuses questions that name the pet, so a personalized answer is usually preceded by "I can't diagnose your pet". Fixing this needs reviewed training data and a gated retrain.
* **Data and evaluation:** Scope labels are synthetic and provisional; the agent and retrieval evaluation datasets are limited. Independent clinical validation has not been established.
* **Local fallback:** Voice transcription is disabled by default locally, and the offline RAG fallback extracts passages rather than generating a Gemini answer.
* **Reports:** Report generation requires editor access to the pet. Historical PDFs retain the citation format used when generated.
* **Infrastructure:** Production normally uses one replica per service, without application autoscaling. ChromaDB is image-backed rather than persistent across image replacements. Schema migrations require a deliberate operator action. The older Cloud Run fallback is not kept synchronized by CD.
* **ML operations:** Automatic retraining has run end to end on `main` after a training-code change, but not yet after a dataset update. The held-out evaluation is not part of the routine deployment gate.

See [docs/BACKLOG.md](docs/BACKLOG.md) for outstanding improvements.

## Repository structure

```text
.github/workflows/ci.yml    CI, retraining and deployment
src/
  frontend-app/            Web UI, unit tests, Playwright
  api-service/             Authentication, care records, reports, community API
  rag-service/             Retrieval, scope screening, answer generation
  chromadb/                Production knowledge index image
  data-collector/          Source validation and snapshots
  data-processor/          Chunking, embedding, indexing
  model-training/          Classifier training and quality gate
  workflow/                Vertex AI pipelines and recorded runs
  deployment/              Deployment tools, monitoring and k8s/Pulumi
knowledge_base/             Curated care sources and retrieval evaluation
data/                       Scope datasets, observation cases and version manifests
db/init/                    Database schema and migrations
tools/                      Evaluation, versioning and CI utilities
docs/                       Design, testing, evidence and screenshots
```

## Documentation

| Guide                                           | Purpose                                                |
| ----------------------------------------------- | ------------------------------------------------------ |
| [SETUP.md](SETUP.md)                             | Local environment and optional cloud integrations      |
| [DEPLOY_K8S.md](DEPLOY_K8S.md)                   | Production deployment, scaling, migration and recovery |
| [docs/DESIGN.md](docs/DESIGN.md)                 | Architecture, data flows and API contract              |
| [docs/TESTING.md](docs/TESTING.md)               | Tests, coverage and documented gaps                    |
| [docs/ASK_EVALUATION.md](docs/ASK_EVALUATION.md) | Ask quality evaluation and personalization             |
| [PIPELINE.md](PIPELINE.md)                       | Data pipeline and reproducibility                      |
| [Model training](src/model-training/README.md)   | Training, retraining and quality gates                 |
| [Vertex AI workflows](src/workflow/README.md)    | Reproducible ML and retrieval workflows                |
| [docs/BACKLOG.md](docs/BACKLOG.md)               | Resolved items and remaining limitations               |
| [DEPLOY.md](DEPLOY.md)                           | Legacy Cloud Run deployment reference                  |
