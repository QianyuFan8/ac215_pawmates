# Environment setup: from a new GCP VM to the running pipeline

What we use (Google Cloud project `ac215-project`):

|           |                                                                                                                                       |
| --------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| VM        | Compute Engine, e2-standard-4 (4 vCPU, 16 GB), Debian 13 (Ubuntu 24.04 works the same), **50 GB** boot disk, zone us-central1-a |
| Identity  | the VM's default service account (`<project-number>-compute@developer.gserviceaccount.com`); no JSON keys anywhere                  |
| On the VM | Docker Engine + Compose v2, git, GitHub CLI; the repo (branch `milestone2`) and a `.env`                                          |
| Optional  | Gemini on Vertex AI (Agent Platform API) for event extraction and RAG answers                                                         |

Our run: VM `instance-20261017-224131`, Docker 29.9.1, Compose v5.6.0. Its logs and outputs are in
[docs/sample_run_vm/](docs/sample_run_vm/).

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

## 3. Get the code (private repo, branch `milestone2`)

```bash
sudo apt update && sudo apt install -y git gh
gh auth login          # GitHub.com → HTTPS → Yes → Login with a web browser:
                       # open github.com/login/device on your laptop and enter the code shown
git clone -b milestone2 https://github.com/QianyuFan8/ac215_pawmates.git betterpaws && cd betterpaws
cp .env.example .env   # defaults: everything offline (local storage, gold transcripts, no LLM)
```

## 4. Run the whole pipeline: one command

```bash
docker compose up -d     # -d = in the background, so a dropped SSH window does not stop it
```

The first run takes 10–20 minutes (base images, Python packages, the two ONNX models). Then:

```bash
docker compose ps -a     # 6 jobs Exited (0), 5 services Up  → screenshot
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

## 6. Optional: Gemini on Vertex AI (no API key)

Our Google Cloud organization disallows API keys, so Gemini is reached with the VM's own identity
(Application Default Credentials): the code gets a short-lived token from the VM and refreshes it.

1. Console › APIs & Services › Enabled APIs & Services: **Agent Platform API** (`aiplatform.googleapis.com`, formerly Vertex AI API) is **Enabled**.
   (The separate "Gemini API", `generativelanguage.googleapis.com`, is the API-key route; we don't use it.)
2. Find the VM's service account and scopes (on the VM):
   ```bash
   curl -s -H "Metadata-Flavor: Google" http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/email; echo
   # -> <project-number>-compute@developer.gserviceaccount.com   
   curl -s -H "Metadata-Flavor: Google" http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/scopes
   # -> https://www.googleapis.com/auth/cloud-platform
   ```
3. Console › **IAM & Admin › IAM › Grant access**: email returned in previous step (`<project-number>-compute@developer.gserviceaccount.com`), role **Agent Platform User**.
4. If the scopes list is not `https://www.googleapis.com/auth/cloud-platform`: VM › **Stop** › **Edit** ›
   Access scopes › **Allow full access to all Cloud APIs** › Save › **Start**, then `docker compose up -d` again.
5. Switch the `.env` to Gemini and restart (check the project ID first:
   `curl -s -H "Metadata-Flavor: Google" http://metadata.google.internal/computeMetadata/v1/project/project-id` and replace `ac215-project` with the actual project id):
   ```bash
   sed -i 's#^LLM_BASE_URL=.*#LLM_BASE_URL=https://aiplatform.googleapis.com/v1/projects/ac215-project/locations/global/endpoints/openapi#; s#^LLM_API_KEY=.*#LLM_API_KEY=adc#; s#^LLM_MODEL=.*#LLM_MODEL=google/gemini-3.5-flash#' .env
   docker compose up -d
   docker compose restart frontend
   ```
6. Repeat §5: `generator` should now be `google/gemini-3.5-flash`. If it says `extractive`, the `llm_error`
   field names the problem (403 = IAM role or scopes missing; new roles can take 1–2 minutes).

## 6b. Optional: voice notes (Speech-to-Text)

`.env.example` ships `STT_BACKEND=none`, so a fresh deployment has no speech backend and the Record tab
says so instead of offering a microphone that cannot work. Typed notes exercise the same agent, so this
step is genuinely optional. To turn voice on:

1. Console › APIs & Services: enable **Cloud Speech-to-Text API** (`speech.googleapis.com`), or:
   ```bash
   gcloud services enable speech.googleapis.com
   ```
2. Give the VM's service account the **Cloud Speech Client** role (`roles/speech.client`), the same account
   as §6:
   ```bash
   PROJECT=$(curl -s -H "Metadata-Flavor: Google" http://metadata.google.internal/computeMetadata/v1/project/project-id)
   NUM=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
   gcloud projects add-iam-policy-binding "$PROJECT" \
     --member="serviceAccount:${NUM}-compute@developer.gserviceaccount.com" --role="roles/speech.client"
   ```
3. On the VM, switch it on **and make sure `GOOGLE_CLOUD_PROJECT` is your own project id** - every Google
   API call is addressed to it, and the placeholder in `.env.example` points at a project you do not own:
   ```bash
   cd ~/betterpaws
   sed -i "s/^STT_BACKEND=.*/STT_BACKEND=google/" .env
   sed -i "s/^GOOGLE_CLOUD_PROJECT=.*/GOOGLE_CLOUD_PROJECT=$(curl -s -H 'Metadata-Flavor: Google' http://metadata.google.internal/computeMetadata/v1/project/project-id)/" .env
   docker compose up -d api
   ```
4. Check it, without writing anything to the database:
   ```bash
   docker compose run --rm --entrypoint python api -c "
   import glob; from app import stt
   r = stt.transcribe(open(sorted(glob.glob('/srv/data/observations/fckd_case01/audio/*.wav'))[0],'rb').read())
   print(r['text'][:120], '|', r['model'], r['confidence'])"
   ```
   Expect the first voice note of the demo case and a confidence around 0.95. A `PERMISSION_DENIED`
   naming a project number you do not recognise means `GOOGLE_CLOUD_PROJECT` is still the placeholder.

Then reload the app: the microphone is live, and the Record tab transcribes what you say before the agent
sees it.

## 7. See the app from your laptop

The app runs on the VM, but its ports are not open to the internet.  Use our`deployment`container to open an SSH tunnel that forwards the laptop's `localhost:8080` to the VM's `localhost:8080`.

Replace `google-username@instance-20261017-224131` with the actual username and instance name, `ac215-project` with the actual project id, `us-central1-a` with the actual instance zone.

```bash
docker compose run --rm --service-ports deployment     # on the laptop, in the repo folder
```

```Shell
gcloud auth login --no-launch-browser # sign in to gcloud cli and copy the verification code back to the terminal
gcloud config set project ac215-project
gcloud compute ssh google-username@instance-20261017-224131 --zone us-central1-a -- -L 0.0.0.0:8080:localhost:8080 -L 0.0.0.0:8000:localhost:8000
```

Open http://localhost:8080 while that SSH session is open.

## 8. Save the evidence and stop paying

```bash
mkdir -p docs/sample_run_vm && cp -r artifacts/* docs/sample_run_vm/
docker compose ps -a > docs/sample_run_vm/logs/ps.txt
docker images | grep -E "REPOSITORY|betterpaws|postgres|chroma" > docs/sample_run_vm/logs/images.txt
docker compose logs --no-color --timestamps | grep -v "GET /health" > docs/sample_run_vm/logs/run.log
git add docs/sample_run_vm && git commit -m "VM run evidence" && git push
```

(`artifacts/` is created by the containers and owned by root, so new files go to `docs/`.) When you are done,
Console › VM instances › **Stop**: a running e2-standard-4 costs about $0.13/hour; a stopped VM only pays for
its disk. After **Start**, run `cd ~/betterpaws && docker compose up -d` again (data volumes are kept).
