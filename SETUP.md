# Environment setup: local development and optional GCP VM

What we use (Google Cloud project `ac215-project-509923`):

|           |                                                                                                                                       |
| --------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| VM        | Compute Engine, e2-standard-4 (4 vCPU, 16 GB), Debian 13 (Ubuntu 24.04 works the same), **50 GB** boot disk, zone us-central1-a |
| Identity  | the VM's default service account (`<project-number>-compute@developer.gserviceaccount.com`); no JSON keys anywhere                  |
| On the VM | Docker Engine + Compose v2, git, GitHub CLI; the repo (branch `main`) and a `.env`                                          |
| Google Cloud services | Speech-to-Text, Cloud Storage bucket, and Gemini on Vertex AI (Agent Platform API), all through the VM's service account (§6) |

Historical reference run: VM `instance-20261017-224131`, Docker 29.9.1, Compose v5.6.0. Its logs and outputs are in
[docs/sample_run_vm/](docs/sample_run_vm/).

## Local development

For ordinary local development, use Git and Docker Compose v2. From a clean checkout of `main`, run `docker compose up -d`, then open http://localhost:8080 after the jobs and services become healthy. See the [README](README.md#prerequisites-and-setup) for local ports and commands. No cloud credentials are needed in the default demo mode.

To test the public sign-in screen locally, use a local `.env` with `AUTH_MODE=google`, `DEMO_LOGIN=1`, a locally generated `SESSION_SECRET` (`openssl rand -base64 48`), `SESSION_COOKIE_SECURE=0` for localhost HTTP, and a valid OAuth web client ID with localhost:8080 as an authorized origin. Keep `STORAGE_BACKEND=local` and the Compose database; do not connect to production for development. Real Google sign-in requires the authorized origin. Never commit `.env` or credentials.

After the seed job finishes with cases 01, 11 and 12, run `docker compose exec api python -m app.scripts.provision_demo` and enter the [three shared passwords](README.md#sign-in-and-choose-a-pet) at the prompts. Sign in as Rita, Dan or Mia through the regular username and password form. Rerun the command to update the passwords.

The following VM guide is optional for cloud-backed pipeline reproduction, not the production deployment procedure. For production GKE, follow [DEPLOY_K8S.md](DEPLOY_K8S.md).

## 1. Create the VM (Google Cloud Console)

Console › **Compute Engine › VM instances › Create instance**:

| Setting                                 | Value                                                                  | Why                                                                                                                                     |
| --------------------------------------- | ---------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| Machine configuration › Region / zone | us-central1 / us-central1-a (any is fine)                              |                                                                                                                                         |
| Machine configuration › Machine type  | Series **E2**, machine type **e2-standard-4**              | building the images and running the reranker need ~8 GB+ RAM; e2-standard-2 (8 GB) works but is slow. Not an Arm series (C4A, N4A, T2A) |
| OS and storage › Boot disk           | Debian 13 or Ubuntu 24.04 LTS (**x86/64**), size **50 GB** | the default 10 GB fills up: our images alone are ~6 GB                                                                                  |
| Security › Access scopes              | **Allow full access to all Cloud APIs**                          | needed for Vertex AI (§6); what the VM may actually do is still decided by IAM roles                                                   |

Click **Create**, then **SSH** in the VM list (opens a terminal in the browser). Check the machine:

```bash
nproc; free -h | head -2; df -h /          # expect 4, ~15Gi, ~49G
```

Disk still 10 GB? Console › **Compute Engine › Disks** › your disk › **Edit** › Size 50 › Save, then
`sudo reboot`, reconnect, check `df -h /` again (the partition grows at boot).

## 2. Install Docker

Use Docker's official script. Do **not** use `sudo apt install docker.io`: that package usually comes without
`docker compose`, which the whole project needs.

```bash
curl -fsSL https://get.docker.com | sudo sh     # Docker Engine + Compose plugin
sudo usermod -aG docker $USER                    # run docker without sudo
```

Close the SSH window and open a new one (the group change needs a new login), then:

```bash
docker run --rm hello-world      # "Hello from Docker!"
docker compose version           # Docker Compose version v2.x or newer
```

## 3. Get the code (main branch)

```bash
sudo apt update && sudo apt install -y git gh
gh auth login          # GitHub.com → HTTPS → Yes → Login with a web browser:
                       # open github.com/login/device on your laptop and enter the code shown
git clone -b main https://github.com/QianyuFan8/ac215_pawmates.git betterpaws && cd betterpaws
cp .env.example .env   # defaults: everything offline (local storage, gold transcripts, no LLM)
```

## 4. Run the whole pipeline: one command

```bash
docker compose up -d     # -d = in the background, so a dropped SSH window does not stop it
```

The first run takes 10–20 minutes (base images, Python packages, the two ONNX models). Then:

```bash
docker compose ps -a     # 7 jobs Exited (0), 5 services Up  → screenshot
docker images | grep -E "REPOSITORY|betterpaws|postgres|chroma"   # 5 + 2 images → screenshot
docker compose logs data-collector kb-preprocess kb-embed-load retrieval-demo retrieval-eval case-ingest | tail -40
```

`docker compose logs -f` shows everything, but `api` and `rag` print a `GET /health` line every 10 seconds
(Docker's health checks); that is normal. Outputs and one log per job are in `artifacts/`.

## 5. Ask a question end to end

The same path the app's Ask tab uses (frontend → api → rag):

```bash
curl -s localhost:8080/api/ask -H 'content-type: application/json' \
  -d '{"question": "How can I get my cat with kidney disease to drink more water?"}' \
  | docker compose exec -T rag python -m json.tool
```

`answer` has `[1]`, `[2]` markers, `citations` lists the sources, `generator` says what wrote the answer
(`extractive` without an LLM, the Gemini model name with §6).

## 6. Google Cloud services (Speech-to-Text, Cloud Storage, Gemini)

The deployment uses three Google Cloud services: Speech-to-Text (transcribes the voice notes), a Cloud
Storage bucket (raw audio, report PDFs, KB snapshots) and Gemini on Vertex AI (event extraction, RAG
answers; the report summary too with `REPORT_SUMMARY=llm`). Our VM run uses all three. `.env.example` defaults to an offline fallback (local
storage, gold transcripts, rule-based extractor, extractive answers) only so that the pipeline also runs on
a machine without access to our project, e.g. a reviewer's laptop; steps 1–4 switch the VM to the services. Our Google Cloud organization disallows API keys, so every
service is reached with the VM's own identity (Application Default Credentials): the code gets a short-lived
token from the VM and refreshes it. No key or JSON file is involved.

**Project ID vs name.** The project's display name is `ac215-project`; its **ID** is `ac215-project-509923`.
Commands and `.env` need the ID. Project IDs are global, so `ac215-project` on its own points to someone
else's project and gives `PERMISSION_DENIED`. Check the ID on the VM:
`curl -s -H "Metadata-Flavor: Google" http://metadata.google.internal/computeMetadata/v1/project/project-id`.

1. **Find the VM's service account and scopes** (on the VM; also shown on the VM's page under *API and
   identity management*):
   ```bash
   curl -s -H "Metadata-Flavor: Google" http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/email; echo
   # -> <project-number>-compute@developer.gserviceaccount.com
   curl -s -H "Metadata-Flavor: Google" http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/scopes; echo
   # -> https://www.googleapis.com/auth/cloud-platform
   ```
   If the scope is not `cloud-platform`: VM › **Stop** › **Edit** › Access scopes › **Allow full access to
   all Cloud APIs** › Save › **Start**. (The scope only allows the call; IAM roles below decide what is permitted.)

2. **Enable the APIs and grant the roles.** Run these in **Cloud Shell** (`>_` in the Console), as a project
   Owner, not on the VM (the VM cannot grant roles to itself). Put the email from step 1 in `SA`:
   ```bash
   PROJECT=ac215-project-509923
   SA=<project-number>-compute@developer.gserviceaccount.com
   gcloud config set project $PROJECT
   gcloud services enable speech.googleapis.com aiplatform.googleapis.com storage.googleapis.com
   gcloud projects add-iam-policy-binding $PROJECT --member="serviceAccount:$SA" --role=roles/speech.client --condition=None
   gcloud projects add-iam-policy-binding $PROJECT --member="serviceAccount:$SA" --role=roles/aiplatform.user --condition=None
   ```
   `roles/speech.client` is *Cloud Speech Client*; `roles/aiplatform.user` is *Agent Platform User* (formerly
   Vertex AI User). Use the **Agent Platform API** (`aiplatform.googleapis.com`), not the separate "Gemini API"
   (`generativelanguage.googleapis.com`), which is the API-key route.

3. **Create the bucket** (private, versioned, same region as the VM) and let the VM read and write it.
   Bucket names are global too, so it carries the project ID:
   ```bash
   gcloud storage buckets create gs://$PROJECT-betterpaws --location=us-central1 --uniform-bucket-level-access --public-access-prevention
   gcloud storage buckets update gs://$PROJECT-betterpaws --versioning
   gcloud storage buckets add-iam-policy-binding gs://$PROJECT-betterpaws --member="serviceAccount:$SA" --role=roles/storage.objectAdmin
   ```

4. **Switch the `.env` on the VM** and restart. This sets every value explicitly, so it also fixes a `.env`
   copied from an older `.env.example` (e.g. one still pointing `LLM_BASE_URL` at OpenAI):
   ```bash
   cd ~/betterpaws
   sed -i 's#^GOOGLE_CLOUD_PROJECT=.*#GOOGLE_CLOUD_PROJECT=ac215-project-509923#;
           s#^STORAGE_BACKEND=.*#STORAGE_BACKEND=gcs#; s#^GCS_BUCKET=.*#GCS_BUCKET=ac215-project-509923-betterpaws#;
           s#^STT_BACKEND=.*#STT_BACKEND=google#; s#^SEED_USE_ASR=.*#SEED_USE_ASR=1#;
           s#^LLM_BASE_URL=.*#LLM_BASE_URL=https://aiplatform.googleapis.com/v1/projects/ac215-project-509923/locations/global/endpoints/openapi#;
           s#^LLM_API_KEY=.*#LLM_API_KEY=adc#; s#^LLM_MODEL=.*#LLM_MODEL=google/gemini-3.5-flash#' .env
   grep -E "^(GOOGLE_CLOUD_PROJECT|STORAGE_BACKEND|GCS_BUCKET|STT_BACKEND|SEED_USE_ASR|LLM_BASE_URL|LLM_API_KEY|LLM_MODEL)=" .env
   docker compose down -v && docker compose up -d     # -v: rerun every job from scratch against the new backends
   ```
   New roles can take 1–2 minutes to apply.

5. **Check each service** (wait until `case-ingest` shows `Exited (0)`; earlier output files stay in
   `artifacts/` and logs are appended, so read the newest lines):
   ```bash
   grep "case=" artifacts/logs/case-ingest.log | tail -1   # storage=gcs stt=google
   curl -s localhost:8002/answer -H 'content-type: application/json' \
     -d '{"question": "how can I help my cat drink more?"}' | python3 -m json.tool | grep -E '"generator"|"llm_error"'
   sed -n '/## Summary/,/###/p' artifacts/case/visit_report.md   # "Mimi, a spayed female cat, had ..." (REPORT_SUMMARY=llm: Gemini prose)
   gcloud storage ls gs://ac215-project-509923-betterpaws/      # audio/ kb/ snapshots/ reports (Cloud Shell)
   ```
   `generator` should be `google/gemini-3.5-flash`. If it says `extractive`, `llm_error` names the problem:
   403 = role or scope missing (or not applied yet); 404 = wrong project ID in `LLM_BASE_URL`, or the model is
   not available to the project (check Vertex AI › Model Garden and change `LLM_MODEL`).

   To test Speech-to-Text on its own, without writing anything to the database:
   ```bash
   docker compose run --rm --entrypoint python api -c "
   import glob; from app import stt
   r = stt.transcribe(open(sorted(glob.glob('/srv/data/observations/case01/audio/*.wav'))[0],'rb').read())
   print(r['text'][:120], '|', r['model'], r['confidence'])"
   ```
   Expect the first voice note of the demo case and a confidence around 0.95. `PERMISSION_DENIED` with a
   project number you do not recognise means `GOOGLE_CLOUD_PROJECT` in `.env` is not your project's ID.
   With `STT_BACKEND=google` the app's Record tab also offers a live microphone; with `none` it says that no
   speech backend is configured, and typed notes still reach the same agent.

### Measure speech-to-text accuracy (all 10 cases)

With step 4's `.env` (STT_BACKEND=google), run the scoring tool inside the api image; it calls Speech-to-Text through
the same `app/stt.py` as the app, for the 113 synthetic voice notes, and writes a report:

```bash
cd ~/betterpaws && git pull
docker compose build api
docker compose run --rm --no-deps -v "$PWD":/repo --entrypoint python api \
  /repo/tools/asr_wer_eval.py --all --out /repo/artifacts/asr
sed -n 1,20p artifacts/asr/asr_eval.md     # WER and key-term recall per case and voice
```

About 14 minutes of audio, so a few minutes to run and well under a dollar of Speech-to-Text. To test vocabulary
hints for the new diseases, run it again with e.g. `-e STT_PHRASES="methimazole,amlodipine,Solensia,lactulose,buprenorphine"`
added after `--no-deps` and compare the two reports.

## 7. See the app from your laptop

The app runs on the VM, but its ports are not open to the internet.  Use our`deployment`container to open an SSH tunnel that forwards the laptop's `localhost:8080` to the VM's `localhost:8080`.

Replace `google-username@instance-20261017-224131` with the actual username and instance name, and `us-central1-a` with the actual instance zone (and the project ID, if you run in a different project).

```bash
docker compose run --rm --service-ports deployment     # on the laptop, in the repo folder
```

```Shell
gcloud auth login --no-launch-browser # sign in to gcloud cli and copy the verification code back to the terminal
gcloud config set project ac215-project-509923
gcloud compute ssh google-username@instance-20261017-224131 --zone us-central1-a -- -L 0.0.0.0:8080:localhost:8080 -L 0.0.0.0:8000:localhost:8000
```

Open http://localhost:8080 while that SSH session is open.

## 8. Preserve run artifacts and stop unused resources

`artifacts/` contains job outputs and logs. Preserve new evidence in a separate run directory rather than overwriting the archived `docs/sample_run_vm/` evidence. Review logs for secrets or private data before committing any artifacts, and use the normal pull-request workflow. Stop the optional VM when it is no longer needed to avoid compute charges. This does not stop the production GKE application.
