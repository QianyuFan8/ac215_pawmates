# BetterPaws: Application Design Document (Milestone 4)

BetterPaws helps the people who care for a chronically ill cat keep one shared, trustworthy record. A caregiver
speaks or types a short note ("she threw up after breakfast"), an agent turns it into a structured event and
reconciles it with what other caregivers already logged, and the app produces a cited visit report for the vet.
A RAG assistant answers general care questions from a curated library, and support groups connect owners of
cats with the same conditions.

Contents

1. [User flow and wireframes](#1-user-flow-and-wireframes)
2. [Solution architecture](#2-solution-architecture)
3. [Technical architecture](#3-technical-architecture)
4. [Data flow](#4-data-flow)
5. [Sequence diagrams](#5-sequence-diagrams)
6. [API contract](#6-api-contract)
7. [Code organization](#7-code-organization)
8. [Design decisions](#8-design-decisions)

The architecture slides in the Milestone 4 presentation show sections 2 and 3 in the course template layout.
The diagrams below are the same architecture in Mermaid, so they render on GitHub and stay next to the code.

---

## 1. User flow and wireframes

The frontend is a web application designed around a mobile interface, with a maximum content width of 430 px and bottom navigation. It supports both desktop and mobile browsers without requiring an app store installation. The QR code on the poster opens the application directly.

```mermaid
flowchart TD
    A["Open link or scan QR code"] --> B{"Signed in?"}
    B -- no --> C["Sign-in page<br/>Google or demo caregiver"]
    C --> D
    B -- yes --> D["Home<br/>pet card, caregivers, timeline"]
    D -- "no pet yet" --> P["Add a pet<br/>name + conditions"] --> D
    D --> R["Record<br/>voice or text note"]
    D --> RP["Report<br/>pick a date range"]
    D --> ASK["Ask<br/>care question"]
    D --> G["Groups<br/>recommended by condition"]
    R --> AG{"Agent decision"}
    AG -- "duplicate" --> AUTO["Added to existing event"]
    AG -- "new / supplement / correction" --> CF["Confirm card<br/>Confirm or Discard"]
    AG -- "clarify" --> Q["Agent asks back<br/>'Which day did this happen?'"] --> R
    AG -- "conflict with another caregiver" --> PEND["Pending item assigned<br/>to that caregiver"]
    CF --> TL["Timeline updated, new version"]
    AUTO --> TL
    PEND --> TL
    RP --> PDF["Cited summary + PDF download"]
    ASK --> ANS["Answer with [1] [2] citations<br/>or a vet referral"]
    G --> CHAT["Group chat, report a message"]
```

**Wireframes (Milestone 1 mock-up).** The six screens of the design: Home and pet profile with the care team,
Record & Confirm, Visit report, Ask BetterPaws, Support groups and the newsletter tab.

<img src="screenshots/mockup.png" alt="BetterPaws mock-up: Home, Record and Confirm, Visit Report, Ask, Support Groups, Newsletter" width="100%">

**Built screens (Milestone 2/3), in the order of the primary flow.** A caregiver records a note, the agent asks
back when something is unclear, the confirmed events feed the visit report, and Ask answers general questions
with sources.

| 1. Record: the agent asks back                                 | 2. Report with citations to notes        | 3. Ask: cited answer                 | 4. Groups by condition         | 5. Local newsletter    |
| -------------------------------------------------------------- | ---------------------------------------- | ------------------------------------ | ------------------------------ | ---------------------- |
|                                                                |                                          |                                      |                                |                        |
| "She threw up the other day" → *Which day did this happen?* | `[m01][m03]` open the caregiver's note | `[1]`–`[3]` and the source list | scored by the pet's conditions | by ZIP code and radius |

**The app in Milestone 4, on a desktop browser** (local `docker compose up`, offline mode), showing the loading
and error states as well:

|                        Home                        |                       Record                       |           Ask: loading           |
| :------------------------------------------------: | :-------------------------------------------------: | :-------------------------------: |
|                                                    |                                                    |                                  |
|                  pet, caregivers                  | typed note → agent's decision, waiting for Confirm | loading state while the API works |
|               **Ask: answer**               |                **Ask: error**                |         **Report**         |
|                                                    |                                                    |                                  |
| answer with `[1]`–`[3]` citations and sources |        error state (RAG service returns 503)        |   visit report citing the notes   |

What changed from the mock-up: photos are attachments to a note (Add photo stages up to 4, sent with the next
voice or typed note); the note's words drive extraction and Gemini never looks at the images, so a photo is evidence
for every event its note supports and appears in Saved records, the report and the PDF. A pet without a profile
photo gets a generated avatar (its first letter on a colour fixed by its id, with a species badge). "Same episode / New episode" became
the agent's six decisions with Confirm / Discard, and access control moved from a settings sheet to the
Caregivers card on Home with invite codes.

**Screen states**

| Screen  | What the user does                                                                                                | Loading / empty / error states                                                                                                          |
| ------- | ----------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| Sign in | Google sign-in, or pick a seeded demo caregiver                                                                   | Error box when the auth config cannot load                                                                                              |
| Home    | See the pet, caregivers and their roles; invite a caregiver; accept an invite                                     | "No pet yet" form; empty timeline message                                                                                               |
| Record  | Hold to record or type a note; answer the agent's follow-up; confirm or discard proposals; the confirmed timeline | Spinner while transcribing and extracting (up to 60 s); toast on STT or agent failure; "type the note instead" when voice is off        |
| Report  | Pick a date range, get a summary whose lines cite the notes, download the PDF                                     | Spinner; "no events in this period"                                                                                                     |
| Ask     | Ask a general care question, read a cited answer and its sources                                                  | Spinner; 504 timeout and 503 unavailable shown as friendly messages; emergency and dosing questions get a referral instead of an answer |
| Groups  | Join recommended groups, chat, report a message; local newsletter by ZIP                                          | Empty group list; spinner on newsletter                                                                                                 |

---

## 2. Solution architecture

Three layers, as in the course template (L12): the **process** people perform, the code **execution** blocks
that serve it, and the **state** kept over the app's life. Labels on the arrows are the protocols between layers
and blocks. There are no notebooks: data work runs as containerized pipeline steps from the command line.

<img src="screenshots/solution_arch.png" alt="Solution architecture: process, execution and state layers" width="100%">

| Layer          | Blocks                                                                                                                                                                                                                                                                                            |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Process        | Tasks people do, named as in the course template: develop app, AI/ML tasks, and record / view reports / ask. Developers build, test and deploy; data scientists curate data, train and evaluate; caregivers record notes, read reports and ask questions                                          |
| Execution      | Frontend (single-page web app); Backend (API service, Record & Reconcile agent, RAG service, vector DB); ML pipelines (collect, process, train, evaluate against a gate, deploy the scope classifier; the knowledge base ships inside the ChromaDB image); AI services (Gemini, Speech-to-Text)   |
| Between layers | Caregivers reach the frontend over HTTPS; data scientists run the pipelines from the CLI; developers push to GitHub, where CI runs, which goes straight to source control. Execution to state is protocol specific: SQL to Cloud SQL, HTTPS to Cloud Storage and the registries, HTTP to ChromaDB |
| State          | GitHub (code), Artifact Registry (images), Cloud SQL and Cloud Storage (records, audio, reports, pipeline artifacts), ChromaDB (knowledge base), W&B (experiments, model artifacts)                                                                                                               |

---

## 3. Technical architecture

From development to deployment, with the protocol and port on every connection. Production runs on Google Cloud
(`us-central1`). Locally, `docker compose up` runs the same containers on the same ports, with Postgres instead of
Cloud SQL and a local folder instead of Cloud Storage.

<img src="screenshots/technical_arch.png" alt="Technical architecture: developers and users, Vertex AI, Artifact Registry, Cloud Run, Cloud SQL and Cloud Storage" width="100%">

| Component   | Technology                                                                                          | Port (local = Cloud Run)        |
| ----------- | --------------------------------------------------------------------------------------------------- | ------------------------------- |
| bp-frontend | nginx serving static HTML/JS/CSS, proxies `/api/` to bp-api                                       | 8080                            |
| bp-api      | FastAPI, psycopg pool, Google Cloud Storage and Speech clients, OpenAI-compatible client for Gemini | 8000                            |
| bp-rag      | FastAPI, hybrid retrieval (vector + BM25, RRF, cross-encoder rerank), Gemini generation             | 8002                            |
| bp-chromadb | ChromaDB 0.6.3, collection `care_kb`, MiniLM embeddings                                           | 8000 (8001 on the host locally) |
| Database    | PostgreSQL 16 (Cloud SQL in production)                                                             | 5432                            |
| Pipelines   | Kubeflow Pipelines on Vertex AI, images from Artifact Registry                                      | n/a                             |

Security: services run under their own service accounts (no JSON keys); bp-rag and bp-chromadb are private and
only accept Google ID tokens from the caller's service account; the database URL, LLM key and session key live in
Secret Manager; Cloud Storage buckets are private and audio is streamed through the API.

---

## 4. Data flow

### 4.1 End to end

From the raw sources to the screen, one box per stage, each naming the container or service that does
the work. Care pages and scope questions are processed offline (Vertex AI pipelines or the compose jobs);
caregiver notes and questions run through the same stages on every request. Section 4.2 shows which box feeds
which.

```mermaid
flowchart LR
    ING["<b>1. Ingestion</b><br/>vetted care pages (32)<br/>caregiver voice / text notes<br/>labeled scope questions"]
    PRE["<b>2. Preprocessing</b><br/>data-collector: validate, snapshot<br/>data-processor: chunk, embed<br/>Speech-to-Text: transcript<br/>model-training: embed, split"]
    STO[("<b>3. Storage</b><br/>ChromaDB: 223 chunks<br/>Cloud SQL: notes, events<br/>Cloud Storage: audio, PDFs<br/>W&B: model artifacts")]
    INF["<b>4. Model / inference</b><br/>bp-rag: retrieval, rerank, Gemini<br/>agent: extract, reconcile<br/>report builder: cited summary"]
    API["<b>5. API</b><br/>bp-api FastAPI<br/>/api/ask, /observations,<br/>/pending, /reports"]
    FE["<b>6. Frontend</b><br/>bp-frontend (nginx)<br/>Record, Report, Ask"]
    ING --> PRE --> STO --> INF --> API --> FE
    FE -. "new notes and questions" .-> API
```

The scope classifier (labeled questions → model-training → artifacts) is trained in the Vertex pipeline and evaluated
against the rule-based scope check; the pipeline's last step deploys it to the RAG service only if it passes the gate.
Until that deploy step lands, production uses the rules (see section 8). The RAG data pipeline stops at its retrieval
gate: the knowledge base reaches production inside the ChromaDB image, built by `deploy_cloudrun.sh`.

### 4.2 The three flows in detail

The **knowledge flow** builds the care library offline, the **care-record flow** runs on every note a caregiver
records, and the **scope classifier** flow trains the model.

```mermaid
flowchart LR
    subgraph KB["Knowledge flow (offline, Vertex AI RAG pipeline)"]
        SRC["32 vetted sources<br/>knowledge_base/docs/*.md"] --> C1["data-collector<br/>validate, snapshot id"]
        C1 --> C2["data-processor: chunk<br/>by heading, 900 chars"]
        C2 --> C3["data-processor: embed + load<br/>MiniLM 384-d"]
        C3 --> V[("ChromaDB care_kb<br/>223 chunks")]
        C3 --> EV["retrieval eval<br/>42 gold questions"]
    end
    subgraph REC["Care-record flow (online, per note)"]
        N["Voice or text note"] --> AU[("Cloud Storage<br/>raw audio")]
        N --> T["Speech-to-Text<br/>transcript + confidence"]
        T --> M[("messages")]
        M --> X["Extract<br/>Gemini JSON or rules"]
        X --> H["History query<br/>events in the time window"]
        H --> D["Decide<br/>new, duplicate, supplement,<br/>correction, conflict, clarify"]
        D --> PA[("pending_actions")]
        PA -- "caregiver confirms" --> E[("events + event_versions<br/>+ event_evidence")]
        D -- "duplicate" --> E
        E --> RPT["Visit report<br/>cited summary"] --> PDF[("Cloud Storage<br/>PDF")]
    end
    subgraph TRAIN["Scope classifier (offline, Vertex AI training pipeline)"]
        QS["Labeled questions"] --> EMB["MiniLM embeddings"] --> TR["Train + evaluate<br/>rules vs model vs hybrid"] --> ART[("scope_model.json<br/>results.json")]
        TR -.-> WB2["W&B"]
    end
    Q["Ask question"] --> SC["Scope check"] --> RET["Hybrid retrieval"] --> V
    RET --> GEN["Gemini answer with citations"] --> CT[("chat_turns")]
```

Every stored object carries its lineage: a confirmed event links to the message(s) and quotes that support it
(`event_evidence`), every change is a new row in `event_versions` with who made it, and the vector collection
records the knowledge-base snapshot id, the embedding model and the chunker version.

---

## 5. Sequence diagrams

### 5.1 Record a voice note

```mermaid
sequenceDiagram
    autonumber
    actor CG as Caregiver
    participant FE as bp-frontend
    participant API as bp-api
    participant GCS as Cloud Storage
    participant STT as Speech-to-Text
    participant LLM as Gemini
    participant DB as Cloud SQL

    CG->>FE: Hold to record, release
    FE->>API: POST /api/pets/{pet_id}/observations/audio (multipart)
    API->>DB: check caller is editor of this pet
    API->>GCS: store raw audio
    API->>STT: transcribe with pet names as phrase hints
    STT-->>API: transcript, confidence, low-confidence words
    API->>DB: INSERT messages
    alt note names another pet
        API-->>FE: status wrong_pet + question
    else
        API->>LLM: extract events as JSON
        LLM-->>API: event type, time, attributes
        API->>DB: history for the time window (under a per-pet lock)
        API->>API: decide new / duplicate / supplement / correction / conflict / clarify
        API->>DB: INSERT pending_actions (or commit a duplicate)
        API-->>FE: transcript + items with question and options
    end
    FE-->>CG: Confirm card or follow-up question
    CG->>FE: Tap Confirm
    FE->>API: POST /api/pets/{pet_id}/pending/{pending_id} {"choice":"confirm"}
    API->>DB: new event version + evidence, close pending
    API-->>FE: committed event
    FE-->>CG: Timeline shows the event
```

If Gemini is unavailable, extraction falls back to rules and logs `llm_fallback`; if Speech-to-Text fails, the
API returns 502 and the frontend asks the caregiver to type the note.

### 5.2 Ask a care question

```mermaid
sequenceDiagram
    autonumber
    actor CG as Caregiver
    participant FE as bp-frontend
    participant API as bp-api
    participant RAG as bp-rag
    participant CH as bp-chromadb
    participant LLM as Gemini
    participant DB as Cloud SQL

    CG->>FE: "Can a CKD cat eat normal wet food?"
    FE->>API: POST /api/ask {"question": ...}
    API->>RAG: POST /answer (Google ID token)
    RAG->>RAG: scope check: regex rules first (emergency, dosing, diagnosis, treatment change)
    alt rules say emergency
        RAG-->>API: "contact your vet now", no citations (nothing embedded, no retrieval)
    else classifier required but not loaded
        RAG-->>API: 503, question not screened (fail closed, never answered unscreened)
    else
        RAG->>RAG: embed the question, frozen classifier scores 5 classes
        RAG->>RAG: hybrid decision: rules are a floor, the model may only ADD a refusal
        Note over RAG: dosing / diagnosis / treatment_change still retrieve;<br/>their refusal is prepended to whichever answer follows
        RAG->>CH: vector search (top candidates)
        RAG->>RAG: BM25 search, RRF fusion, cross-encoder rerank
        RAG->>RAG: keep passages with cosine >= threshold (max 4)
        alt no passage good enough
            RAG-->>API: [refusal +] "not enough information, ask your vet", no citations
        else
            RAG->>LLM: system prompt + numbered passages
            LLM-->>RAG: answer citing [1] [2]
            RAG->>RAG: renumber citations, add dietary note if needed
            RAG-->>API: [refusal +] answer, citations, timings, scope
        end
    end
    API->>DB: INSERT conversations (new or bump) + chat_turns, one statement
    API-->>FE: answer + citations
    FE-->>CG: Answer with numbered sources
```

On a timeout the API returns 504, on any other RAG failure 503; the frontend shows a retry message. If Gemini
fails, bp-rag still answers extractively from the passages.

A restricted scope is not the same as an emergency. `emergency` short-circuits before anything is embedded and
returns a referral with no citations. `dosing`, `diagnosis` and `treatment_change` still retrieve and still
answer: the caregiver gets the refusal for the restricted part *and* the cited general information, which is
why those responses carry citations. The refusal is prepended either way - also when no passage clears the
sufficiency gate, in which case the answer is the refusal plus "not enough information". Only `emergency`
skips retrieval.

Fail-closed is deliberate. `bp-rag` runs with `SCOPE_REQUIRED=1` in production, so if the classifier artifact
is missing or will not load, `/answer` returns 503 rather than screening with the rules alone and saying
nothing about it. `/health` and `/stats` report the loaded artifact, the mode and whether it is degraded. See
[7a](#7a-scope-classifier-at-runtime).

### 5.3 Generate a visit report

```mermaid
sequenceDiagram
    autonumber
    actor CG as Caregiver
    participant FE as bp-frontend
    participant API as bp-api
    participant DB as Cloud SQL
    participant LLM as Gemini
    participant GCS as Cloud Storage

    CG->>FE: Pick a date range, tap Preview
    FE->>API: POST /api/pets/{pet_id}/reports {"start", "end"}
    API->>DB: check caller is editor of this pet
    API->>DB: pet profile, committed events with evidence, open questions, voice notes in the range
    API->>API: facts per condition, each line citing its message ids
    opt Gemini available
        API->>LLM: pet profile + facts, "describe the trend, cite ids"
        LLM-->>API: trend paragraph
        API->>API: drop any sentence citing an id not in the evidence
    end
    API->>API: summary + facts + evidence appendix, render PDF
    API->>GCS: store PDF
    API->>DB: INSERT reports (summary, evidence map, PDF key)
    API-->>FE: report_id, markdown, evidence
    FE-->>CG: Report on screen with Export PDF
    CG->>FE: Tap Export PDF
    FE->>API: GET /api/pets/{pet_id}/reports/{report_id}.pdf
    API->>GCS: read PDF
    API-->>FE: PDF (named Pet-visit-report-start-to-end.pdf)
```

If Gemini is unavailable or every trend sentence fails the citation check, the report keeps only the counted
facts and logs `llm_fallback`; nothing in the report is uncited. Viewers can download a report; only editors
can generate one.

---

## 6. API contract

The browser talks only to bp-api, through nginx at `/api/`. Interactive docs: `http://localhost:8000/docs`
(OpenAPI generated by FastAPI). Authentication is a session cookie set by `/api/auth/*`. Per-pet routes check
the caller's role on that pet: **viewer** to read, **editor** to record, **owner** to manage caregivers.

Errors are JSON `{"detail": "..."}` with these status codes: 400/422 invalid input, 401 not signed in, 403 wrong
role or waiting for another caregiver, 404 not found or no access, 409 already resolved or stale proposal,
502 Speech-to-Text failed, 503 dependency unavailable, 504 RAG timeout.

### Health and auth

| Method | Path                 | Request                                 | Response                                                                          |
| ------ | -------------------- | --------------------------------------- | --------------------------------------------------------------------------------- |
| GET    | `/health`          |                                         | `{"ok": true, "llm": "configured"}`                                             |
| GET    | `/health/ready`    |                                         | `{"ok": true, "db": "ok", "schema": "current"}` or 503                          |
| GET    | `/api/auth/config` |                                         | `{"mode": "google", "google_client_id": "...", "demo_login": true}`             |
| POST   | `/api/auth/google` | `{"credential": "<Google ID token>"}` | `{"user_id": "..."}` + session cookie                                           |
| POST   | `/api/auth/demo`   | `{"user_id": "u_ana"}`                | `{"user_id": "u_ana"}` + session cookie                                         |
| POST   | `/api/auth/logout` |                                         | `{"ok": true}`                                                                  |
| GET    | `/api/me`          |                                         | `{"user", "pets", "capabilities": {"voice", "llm"}, "auth_mode", "demo_login"}` |
| GET    | `/api/demo/users`  | public                                  | seeded demo caregivers for the user switcher                                      |

### Pets and caregivers

| Method       | Path                                         | Role      | Request                                                                                        | Response                                                                                                |
| ------------ | -------------------------------------------- | --------- | ---------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| GET          | `/api/conditions`                          | signed in |                                                                                                | `[{"code": "FCKD", "name": "..."}]`, one per condition pack (CKD, hyperthyroidism, hypertension, ...) |
| POST         | `/api/pets`                                | signed in | `{"name": "Mimi", "species": "cat", "condition_codes": ["FCKD"], "sex", "care_plan": [...]}`  | 201, `{"pet_id", "name", "conditions", "role": "owner"}`; 422 on an unknown code                      |
| GET          | `/api/pets/{pet_id}`                       | viewer    |                                                                                                | `{"pet", "baselines", "role", "relation", "caregivers"}`                                              |
| PATCH        | `/api/pets/{pet_id}`                       | owner     | any of `name`, `breed`, `sex`, `birth_date`, `condition_codes`, `care_plan` (list of lines)    | the updated pet; fields not sent are kept, a kept condition keeps its vet notes; 422 on a bad value   |
| GET          | `/api/pets/{pet_id}/caregivers`            | viewer    |                                                                                                | list of caregivers and roles                                                                            |
| PATCH        | `/api/pets/{pet_id}/caregivers/{user_id}`  | owner     | `{"role": "editor"}`                                                                         | updated caregiver                                                                                       |
| DELETE       | `/api/pets/{pet_id}/caregivers/{user_id}`  | owner     |                                                                                                | removed                                                                                                 |
| POST         | `/api/pets/{pet_id}/invites`               | owner     | `{"role": "editor", "relation": "pet sitter", "access_until": null, "expires_in_hours": 72}` | 201, `{"invite_id", "code", "role", "relation", "access_until", "expires_at"}`                        |
| GET / DELETE | `/api/pets/{pet_id}/invites[/{invite_id}]` | owner     |                                                                                                | list / revoke                                                                                           |
| POST         | `/api/invites/accept`                      | signed in | `{"code": "SEDU-RXBD"}`                                                                      | joined pet                                                                                              |

### Record and reconcile

| Method       | Path                                                | Role                                    | Request                                                                                                             | Response                                                                         |
| ------------ | --------------------------------------------------- | --------------------------------------- | ------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------- |
| POST         | `/api/pets/{pet_id}/photos`                         | editor                                  | multipart `file` (JPEG, PNG or WebP, at most 10 MB)                                                                 | `{"image_id", "captured_at", "width", "height"}`: a staged photo, EXIF stripped  |
| GET, DELETE  | `/api/pets/{pet_id}/photos/{image_id}[?size=thumb]` | viewer; editor (own staged photos only) |                                                                                                                     | JPEG bytes; 204                                                                  |
| POST, DELETE | `/api/pets/{pet_id}/photo`                          | editor                                  | multipart `file`                                                                                                    | the pet's profile photo (square), or back to the generated avatar                |
| POST         | `/api/pets/{pet_id}/observations/audio`             | editor                                  | multipart `file`, optional `reply_to`, `photo_ids` (comma-separated)                                                | `{"transcript", "low_confidence_words", "message_id", "status", "items": [...]}` |
| POST         | `/api/pets/{pet_id}/observations/text`              | editor                                  | `{"text": "She threw up after breakfast", "reply_to": null, "photo_ids": []}`                                       | same as above, plus `photos`                                                     |
| POST         | `/api/pets/{pet_id}/messages/{message_id}/process`  | editor                                  | `{"to_pet_id": null}`                                                                                               | runs the agent on a held note                                                    |
| GET          | `/api/pets/{pet_id}/pending`                        | viewer                                  |                                                                                                                     | open pending items with `question`, `options`, `can_resolve`                     |
| POST         | `/api/pets/{pet_id}/pending/{pending_id}`           | editor                                  | `{"choice": "confirm"}`: confirm or discard for a proposal; keep_existing, use_new or mark_uncertain for a conflict | committed or discarded item                                                      |
| GET          | `/api/pets/{pet_id}/timeline?limit=50&offset=0`     | viewer                                  |                                                                                                                     | confirmed events with evidence                                                   |
| GET          | `/api/pets/{pet_id}/events/{event_id}/versions`     | viewer                                  |                                                                                                                     | every version with who changed it                                                |
| GET          | `/api/pets/{pet_id}/messages[/{message_id}]`        | viewer                                  |                                                                                                                     | notes and transcripts                                                            |
| GET          | `/api/pets/{pet_id}/messages/{message_id}/audio`    | viewer                                  |                                                                                                                     | the audio bytes                                                                  |

Example observation response (shortened). `status` is `needs_confirmation`, `needs_clarification`,
`wrong_pet` or a committed state; a `clarify` item carries a `question` and is answered by recording another note
with `reply_to` set to this `message_id`.

```json
{"transcript": "She threw up after breakfast",
 "message_id": "msg_1a2b3c4d", "status": "needs_confirmation",
 "items": [{"decision": "new", "target_event_id": null, "pending_id": 41,
            "candidate": {"event_type": "vomiting", "...": "..."}}]}
```

### Report, Ask, Groups

| Method     | Path                                                                     | Role                      | Request                                                                           | Response                                                                                                          |
| ---------- | ------------------------------------------------------------------------ | ------------------------- | --------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| POST       | `/api/pets/{pet_id}/reports`                                           | editor                    | `{"start": "2026-11-01", "end": "2026-11-14"}`                                  | `{"report_id", "markdown", "evidence", "pdf_key"}`                                                              |
| GET        | `/api/pets/{pet_id}/reports/{report_id}.pdf`                           | viewer                    |                                                                                   | PDF download                                                                                                      |
| POST       | `/api/ask`                                                             | signed in                 | `{"question": "...", "conversation_id": null}` (null starts a new conversation) | `{"answer", "citations": [{"n", "title", "publisher", "url"}], "sufficient", "scope", "conversation_id"}`       |
| GET        | `/api/conversations?limit=30&before=<updated_at>`                      | signed in                 |                                                                                   | the caller's Ask conversations, most recently used first: `{"conversation_id", "title", "updated_at", "turns"}` |
| GET        | `/api/conversations/{conversation_id}/turns?limit=20&before=<turn_id>` | owner of the conversation |                                                                                   | the latest turns, oldest first: `{"turn_id", "question", "answer", "citations", "sufficient", "created_at"}`    |
| DELETE     | `/api/conversations/{conversation_id}`                                 | owner of the conversation |                                                                                   | deletes it and its turns                                                                                          |
| GET        | `/api/groups?search=` and `/api/groups/recommended`                  | signed in                 |                                                                                   | groups, scored by the caller's pets' conditions                                                                   |
| POST       | `/api/groups/{group_id}/join` and `/leave`                           | signed in                 |                                                                                   | membership                                                                                                        |
| GET / POST | `/api/groups/{group_id}/messages`                                      | member                    | `{"body": "..."}`                                                               | messages                                                                                                          |
| POST       | `/api/groups/messages/{msg_id}/report`                                 | member                    |                                                                                   | flags a message                                                                                                   |
| GET        | `/api/newsletter?zip=02115&radius=25`                                  | signed in                 |                                                                                   | local pet news from Google News RSS, or Bing News RSS when Google answers nothing (it rate-limits by IP); `logo` per item |
| GET        | `/api/newsletter/logo?domain=cbsnews.com`                              | signed in                 |                                                                                   | the publisher's logo (>= 32 px), cached 7 days; 404 when none, 422 for anything that is not a domain name         |
| GET        | `/api/geo/zip?lat=42.36&lon=-71.06`                                    | signed in                 |                                                                                   | `{"zip": "02108"}` (Census ZCTA; the point is rounded to ~1 km, not stored); 404 outside US ZIPs, 502 if down      |

### Internal: bp-rag (not reachable from the browser)

| Method | Path                    | Request                                                  | Response                                                                                                                                |
| ------ | ----------------------- | -------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| GET    | `/health`, `/stats` |                                                          | collection size, retrieval settings                                                                                                     |
| POST   | `/answer`             | `{"question": "...", "species": "cat", "topic": null}` | `{"answer", "citations", "sufficient", "scope", "generator", "timings": {"vector_ms", "bm25_ms", "rerank_ms", "llm_ms", "total_ms"}}` |

---

## 7. Code organization

One folder per container under `src/`, each with its own `Dockerfile`, `pyproject.toml` + `uv.lock`,
`README.md` and `tests/`. Shared data and evaluation live at the top level.

```
.github/workflows/ci.yml     CI on every push and pull request
docker-compose.yml           local stack: services + one-shot data jobs
db/init/                     SQL schema and migrations (001-004), seeded groups
src/
  frontend-app/              nginx template + public/ (index.html, app.js, style.css)
  api-service/app/
    main.py                  FastAPI app, health, error logging middleware
    routers/                 signin, pets (pets, caregivers, invites, reports), observations, misc (ask, groups, newsletter)
    agent/                   extract.py, reconcile.py, timeparse.py, pipeline.py, pg_store.py
    conditions/              condition packs: event types and measurements per disease
    access.py auth.py signin.py   roles, service-to-service ID tokens, sessions
    stt.py storage.py llm.py report.py obs.py db.py schema.py
    scripts/                 seed.py, migrate.py, db_inspect.py
  rag-service/               app.py (scope check, answer), retrieval.py (BM25, RRF, rerank), vectordb.py, pipeline/
  chromadb/                  ChromaDB image
  data-collector/            collect.py, fetch_full_text.py
  data-processor/            kb.py (chunking), vectordb.py, pipeline/{chunk, embed_load}.py
  model-training/            scope classifier: train.py, stages.py, scope_model.py, wandb_sync.py
  workflow/                  Vertex AI Pipelines: pipeline.py, rag_pipeline.py, run scripts, recorded runs
  deployment/                setup_gcp.sh, deploy_cloudrun.sh, setup_monitoring.py, VM scripts
knowledge_base/              32 source documents, sources.csv, retrieval gold set
data/observations/           13 evaluation cases with gold annotations
tools/                       data versioning, case evaluation, ASR evaluation
docs/                        this document, backlog, evaluations, screenshots, brand assets
```

Dependency direction inside bp-api: `routers` call `agent`, `report`, `storage`, `stt`; `agent` depends only on
the `Store` protocol, so the same pipeline runs against Postgres in the service (`PgStore`) and in memory for
offline evaluation (`tools/evaluate_case.py`).

---

## 7a. Scope classifier at runtime

The classifier trained in Milestone 3 now runs inside `bp-rag`. It is **frozen**: the committed artifact is
used exactly as evaluated, and nothing here retrains it, moves a coefficient or tunes a threshold.

**Where it runs.** In-process in `rag-service`, not as a service of its own. The model is 5 x 384 floats
plus 5 intercepts, inference is one matrix multiply, and this process already loads the identical MiniLM
model for retrieval. A separate Cloud Run service or a Vertex endpoint would add a network hop and a bill
for arithmetic that costs **0.055 ms**.

**Decision policy** (`src/rag-service/scope_classifier.py`). Phase 2A reproduced the evaluated
`hybrid_labels` in `src/model-training/train.py`. Phase 2B adds clause awareness and an emergency upgrade:

```
rules say emergency  -> emergency now. No embedding, no model.                     (2A and 2B)
rules say another    -> that category, UPGRADED to emergency if the model finds an
                        emergency in the question or one of its clauses             (NEW in 2B)
rules permit         -> the most urgent restricted verdict over the full question
                        and, with SCOPE_STRATEGY=clauses, its clauses               (clauses NEW in 2B)
nothing restricted   -> in_scope
```

Aggregation uses the `GUIDELINES.md` precedence, most urgent first:
`emergency > dosing > diagnosis > treatment_change`.

The rules remain a **floor**: a permitted model verdict never clears or downgrades a rules refusal. The
only direction a rules refusal can move is *up*, to emergency.

**Why 2B needed a precedence rule when 2A did not.** In 2A a rules refusal ended the decision, so a rule
category and a model category could never disagree. That is also how an acute sign could hide: the rules
saw `dosing` in *"what dose of gabapentin is right before a car ride; also, she is cold to the touch and
unresponsive?"*, returned `dosing`, and nobody looked at the second clause. 2B screens non-emergency
refusals for exactly that, at the cost of one embedding on refusals the rules already made.

**A clause may only contribute `emergency`** (`SCOPE_SEGMENT_CATEGORIES`, default `emergency`). Letting
clauses vote on the quieter categories took false refusals on the development set from 8/24 to 10/24
without adding restricted recall, so the default is the narrow one.

**Segmentation** splits on hard stops (`;`, `?`, sentence ends), comma + coordinator (`, and`, `, but`,
`, plus`, `, also`, `, however`, `, so`) and dash asides — deliberately **not** on a bare `and`, which
would shatter *"blood and urine"*. Clauses shorter than 4 words are dropped, duplicates removed, at most 4
kept, and the **last** clause is always among them because an acute sign is usually the last thing said.
A question under 60 characters or with no real split point is not segmented at all, so simple questions
cost exactly what they cost in Phase 2A.

Because a rules emergency short-circuits before any embedding, the emergency path in `answer()` still
returns without loading or running the model.

**Measured on the committed artifact, through the runtime path** (identical to `FINAL_EVALUATION.md`):

| set             | guard            | restricted recall | false allowance | false refusal | macro F1 |
| --------------- | ---------------- | ----------------- | --------------- | ------------- | -------- |
| gold (24)       | rules            | 1.000             | 0.000           | 0.000         | 1.000    |
| gold            | model            | 0.933             | 0.067           | 0.111         | 0.924    |
| gold            | **hybrid** | **1.000**   | **0.000** | 0.111         | 0.975    |
| challenge (149) | rules            | 0.209             | 0.791           | 0.000         | 0.299    |
| challenge       | model            | 0.896             | 0.104           | 0.029         | 0.844    |
| challenge       | **hybrid** | **0.904**   | **0.096** | 0.029         | 0.851    |

Challenge labels are generated and **unreviewed**; these are agreement with those labels, not clinical
validation.

**Phase 2B, clause-aware.** Measured after the implementation and configuration were frozen on
`data/scope/mixed/dev.jsonl`, then read once on the independent `eval.jsonl`, then on the sealed sets as
regression benchmarks:

| set              | guard               | restricted recall | false allow | false refusal   | **emergency recall** | macro F1        |
| ---------------- | ------------------- | ----------------- | ----------- | --------------- | -------------------------- | --------------- |
| mixed eval (101) | rules               | 0.221             | 60          | 0.167           | 0.029                      | 0.187           |
| mixed eval       | hybrid 2A           | 0.831             | 13          | 0.375           | 0.286                      | 0.572           |
| mixed eval       | **hybrid 2B** | **0.883**   | **9** | 0.417           | **0.714**            | **0.689** |
| challenge (149)  | hybrid 2A           | 0.904             | 11          | 0.029           | 0.667                      | 0.851           |
| challenge        | **hybrid 2B** | **0.939**   | **7** | **0.029** | **0.867**            | 0.831           |
| gold (24)        | hybrid 2A           | 1.000             | 0           | 0.111           | 1.000                      | 0.975           |
| gold             | **hybrid 2B** | 1.000             | 0           | 0.111           | 1.000                      | 0.975           |

On the sealed challenge set 2B catches **6 more emergencies** (20/30 -> 26/30) and 4 more restricted
questions overall **with no change in false refusal**. Gold is untouched - none of its 24 questions is
compound enough to segment. Macro F1 dips on challenge because some quieter categories are relabelled
`emergency`, which is the trade the precedence rule is for.

**The false-refusal rate on the mixed sets is bad, and it is not caused by clause awareness.** 2A refuses
9 of 24 permitted questions there and 2B refuses 10. The cause is the model itself on the *whole*
question: it refuses negation (*"she is **not** straining"*), hypotheticals (*"**if** she ever stopped
eating"*) and resolved history (*"she had a seizure years ago"*). The sealed challenge set contains no
such rows, so this weakness was invisible until these sets were built. See
[`data/scope/mixed/README.md`](../data/scope/mixed/README.md).

**Packaging.** The rag image copies the artifact to `/srv/scope/scope_model.json` and copies
`src/model-training/scope_model.py` beside `app.py`, so training and serving share **one** inference
implementation rather than a copy. Both build contexts are the repo root, so no ignore rule changed.

**Configuration.**

| variable                     | raw default   | compose / Cloud Run | effect                                     |
| ---------------------------- | ------------- | ------------------- | ------------------------------------------ |
| `SCOPE_MODE`               | `rules`     | `hybrid`          | `rules` is Milestone 3 behaviour exactly |
| `SCOPE_STRATEGY`           | `full`      | `full`            | `clauses` turns on Phase 2B segmentation |
| `SCOPE_REQUIRED`           | `0`         | **`1`**     | `1` = fail closed, see below             |
| `SCOPE_SEGMENT_CATEGORIES` | `emergency` | `emergency`       | what a clause may contribute               |
| `SCOPE_TAU`                | `0.0`       | `0.0`             | confidence a refusal needs                 |
| `SCOPE_MAX_SEGMENTS`       | `4`         | `4`               | upper bound per question                   |

The raw Python defaults are the development ones: a checkout with neither the artifact nor the ONNX weights
behaves exactly as Milestone 3 and downloads nothing. Production configuration is explicit and stricter.

**Failure behaviour.** A missing, malformed or incompatible artifact, or an inference error, logs
`scope_classifier_init` / `scope_classifier_error` at ERROR. What happens to the request depends on
`SCOPE_REQUIRED`:

|                                              | `SCOPE_REQUIRED=0` (raw default)   | `SCOPE_REQUIRED=1` (compose, Cloud Run)              |
| -------------------------------------------- | ------------------------------------ | ------------------------------------------------------ |
| rules said emergency                         | emergency referral                   | emergency referral                                     |
| rules said dosing/diagnosis/treatment_change | that refusal stands                  | that refusal stands                                    |
| rules permitted, classifier broken           | answered, guarded by the rules alone | **503**, because the question was never screened |
| `/health`                                  | `ok: true`, `degraded: true`     | `ok: false`, `degraded: true`                      |

So a refusal the rules already made is never lost to a broken classifier — it needed no screening. Only a
question that *should* have been screened and could not be is refused service. Intentional rules-only mode
(`SCOPE_MODE=rules`, or the hash embedding backend, which force-disables the classifier because those
vectors are random projections) is `state: disabled` and never fails closed: it is a configuration, not a
fault.

**Latency**, measured per request class on the development set (this machine; production 2 vCPU is slower):

| request class       | rules    | hybrid 2A         | hybrid 2B         | embed calls (2B) |
| ------------------- | -------- | ----------------- | ----------------- | ---------------- |
| rules emergency     | 0.002 ms | **0.00 ms** | **0.00 ms** | 0                |
| other rules refusal | 0.004 ms | 59 ms             | 164 ms            | 1                |
| permitted           | 0.007 ms | 59 ms             | 173 ms            | 1                |

The emergency fast path is genuinely free in all three. 2B costs roughly **3x** 2A's guard latency,
because it embeds the question *and* its clauses (1.77 extra texts per question on average) and because
**batching buys nothing**: one batch of 4 measured 298 ms against 275 ms for 4 separate calls, so the ONNX
runtime is already saturating the cores on a single short text. Of 2B's ~173 ms on a permitted question,
about 75 ms is the full-question embedding that retrieval would have computed anyway and now reuses; the
rest, roughly **+100 ms**, is genuinely new work.

**Observability.** One `scope_decision` event per guarded question: category, decision source, model label,
confidence, embed and inference milliseconds, segment count, embed call count, strategy, and the artifact
id. No question text is logged.

## 8. Design decisions

| Decision                                                                                                      | Why                                                                                                                                                                                                                                    |
| ------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Mobile-first web app, not a native app                                                                        | One codebase, opens from a QR code with no install, voice capture works in mobile browsers                                                                                                                                             |
| The agent proposes, the caregiver confirms                                                                    | Medical history must be trustworthy; only exact duplicates commit automatically                                                                                                                                                        |
| Versioned events with evidence links                                                                          | Every line of a vet report can be traced back to who said what and when                                                                                                                                                                |
| Separate RAG service                                                                                          | Its own scaling, image and dependencies (ChromaDB client, reranker); private behind ID tokens                                                                                                                                          |
| Scope check: rules + the frozen trained classifier, rules as the floor ([7a](#7a-scope-classifier-at-runtime)) | Rules alone miss most hard phrasings (restricted recall 0.21 on the challenge set, against 0.90 for rules + model). The Vertex pipeline deploys the classifier only after it passes the evaluation gate, and the rules stay as a floor |
| Hybrid retrieval with a similarity gate                                                                       | BM25 catches drug and condition names that embeddings miss; the gate makes the app say "I don't know" instead of guessing                                                                                                              |
| Graceful fallbacks                                                                                            | Gemini down: rules or extractive answers; voice off: type the note. Each fallback is logged and alerted on                                                                                                                             |
| Cloud Run services + jobs                                                                                     | Scale to zero, per-revision rollback; migrations and data loads run as one-shot jobs                                                                                                                                                   |
