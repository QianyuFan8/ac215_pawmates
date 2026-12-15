# BetterPaws: Application design

BetterPaws is a responsive web application for shared cat-care records, evidence-linked veterinary visit reports and general care information. This document describes the current architecture; deployment operations are in [DEPLOY_K8S.md](../DEPLOY_K8S.md).

## 1. User flow and wireframes

The public landing page supports Google sign-in and seeded demo access. On desktops the headline, introduction and sign-in card (email and password, then "or" and Google) form the left column, and the illustration with the four features in a 2 x 2 grid forms the right; all of it fits a 1280 x 650 browser window. On phones and tablets the sign-in form comes before the illustration. Home displays the selected pet, care plan and care team. The authenticated application shares state and behavior across mobile, tablet and desktop. Mobile uses bottom navigation; wider screens use a rail or sidebar. Record, Report, Ask and Groups retain their respective permissions and workflows. Successful sign-in (Google or demo) and switching the demo caregiver in Settings clear the remembered screen, pet, Ask conversation and unsent text, then open Home on the new caregiver's first pet; a refresh or a resize within one session keeps the current screen. At 1024 px and wider, Record places the saved-records timeline beside the recorder and pending confirmations (one timeline element moved between the inline column and the phone/tablet panel), and Groups separates discovery on the left from participation (your groups and the open discussion) on the right. The open group discussion keeps its header and composer in view while the messages scroll; it shows the caregiver's own messages on the right and others on the left, centred time separators instead of a time under every message, and a per-message menu for reporting. The Record calendar opens a year or month picker from its title and has a Today button beside the month arrows. Report lists the pet's saved reports by period with their generation time and a PDF download, and both Record and Report tell a caregiver without a pet to add or join one. See the [current screenshots](../README.md#application-showcase).

```mermaid
flowchart TD
    A["Open link or scan QR code"] --> B{"Signed in?"}
    B -- no --> C["Sign-in page<br/>Google or demo caregiver"]
    C --> D
    B -- yes --> D["Home<br/>pet card, caregivers"]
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
    RP --> PDF["Numbered evidence + PDF download"]
    ASK --> ANS["Answer with [1] [2] citations<br/>or a vet referral"]
    G --> CHAT["Group chat, report a message"]
```

## 2. Solution architecture

```mermaid
flowchart LR
    subgraph Process
        CG[Caregivers: record, reconcile, report, ask]
        DEV[Developers: test and release]
        ML[Data and ML: curate, train, evaluate]
    end
    subgraph Execution
        FE[Responsive frontend] --> API[FastAPI + reconciliation + reports]
        API --> RAG[Scope guard and RAG]
        PIPE[Data and training pipelines]
        CI[GitHub Actions and Pulumi]
    end
    subgraph State
        DB[(Cloud SQL)]
        STORE[(Cloud Storage)]
        CH[(ChromaDB)]
        REG[(Artifact Registry and approved model versions)]
    end
    CG --> FE
    DEV --> CI
    ML --> PIPE
    API --> DB
    API --> STORE
    RAG --> CH
    PIPE --> REG
    CI --> REG
    REG --> RAG
```

Caregiver notes become structured proposals through text extraction and reconciliation. Confirmed events keep their original messages and revisions. Retrieval uses a separate curated knowledge base rather than treating the care record as medical ground truth.

## 3. Technical architecture

```mermaid
flowchart LR
    U[Browser] -->|HTTPS| IN[Google-managed Ingress]
    subgraph GKE[betterpaws GKE Autopilot namespace]
        IN -->|Web assets| FE[frontend / nginx]
        IN -->|API and OpenAPI| API[api / FastAPI]
        API --> PROXY[Cloud SQL Auth Proxy sidecar]
        API --> RAG[rag / scope guard + retrieval]
        RAG --> CH[(chromadb)]
        CHECK[Schema check Job] -.-> API
    end
    PROXY --> DB[(Cloud SQL PostgreSQL)]
    API --> CS[(Cloud Storage)]
    API --> STT[Speech-to-Text]
    API --> GEM[Gemini on Vertex AI]
    RAG --> GEM
    SE[Secret Manager / encrypted Pulumi state] -.-> GKE
    MOD[(Approved classifier artifacts in GCS)] --> RAG
    CI[GitHub Actions] --> AR[Artifact Registry]
    AR --> GKE
    CI -->|Workload Identity Federation / Pulumi| GKE
```

The browser cannot directly access RAG or ChromaDB in production. Internal services use ClusterIP and NetworkPolicies; application access is enforced by API sessions and pet roles. Runtime service accounts use Workload Identity. The database readiness check gates rollout; the migration job is deliberately invoked by an operator when needed. See [Kubernetes guide](../DEPLOY_K8S.md#what-runs-where).

Local Compose runs PostgreSQL and ChromaDB in volumes, plus the same API, RAG and frontend services and one-shot ingestion/indexing jobs. Local offline mode disables voice transcription and uses rule-based extraction and extractive responses when no LLM is configured.

## 4. Data flow

### Care records

1. The API checks session and pet permissions, stores the note and any attached media, and transcribes audio when enabled.
2. The agent extracts structured events using condition packs and reconciles them with previous observations. Proposals, conflicts and clarifications preserve provenance.
3. Caregiver confirmation or conflict resolution updates events and version history. Original message evidence remains available; photos are attachments rather than model inputs.
4. Reports read confirmed and unresolved observations within the requested date range. A deterministic citation map links the summary, observations, preview and PDF to the same original messages. Missing observations are not evidence of absent symptoms.

### Knowledge and model data

```mermaid
flowchart LR
    SRC[Curated source documents] --> SNAP[Validate and snapshot] --> CHUNK[Chunk] --> EMB[MiniLM embeddings] --> INDEX[(ChromaDB index)]
    INDEX --> EVAL[Retrieval evaluation]
    Q[Care question] --> GUARD[Rules and approved classifier] --> RET[Hybrid retrieval and rerank]
    INDEX --> RET --> GEN[Gemini or extractive response]
    DATA[Labelled scope questions] --> PRE[Validate and embed] --> TRAIN[Train and evaluate] --> GATE{Validation gate}
    GATE -->|Approved on main| STORE[Versioned model artifact]
    STORE --> GUARD
    GATE -->|Rejected| STOP[Do not release candidate]
```

The RAG data evaluation workflow does not directly publish to production. The production vector index is packaged in the ChromaDB image. The classifier release workflow is separate from the optional Vertex AI training pipeline; CI approves and publishes versioned artifacts before the GKE rollout. See [PIPELINE.md](../PIPELINE.md).

### Shared demo households

The public demo signs visitors in as seeded caregivers, so one visitor's changes reach the next. The seeded households are the case profiles the seed job loads (`data/observations/*/pet_profile.json`); a pet is protected when it is one of them and its owner is a seeded demo user (`users.is_demo`), so a real account's pet never is. On a protected pet the seeded caregivers cannot be removed, leave or have their access changed, and the pet's details and profile photo cannot be edited (403, with an explanation). Recording, confirmation, correction, reports, Ask and groups are unaffected, and caregivers a visitor invites remain manageable. The app hides the unavailable actions and explains why; `DEMO_PROTECT=0` disables the guard. No schema change is involved.

### Pet Care News (Newsletter)

1. **Retrieve.** For a ZIP code and search area (Near me, City & nearby, Statewide), the API runs eight bounded searches in parallel on Google News RSS, falling back to Bing News RSS when Google refuses. Four searches name the area (shelters and adoption, pet events, veterinary services, local pet rules); four do not (food and medication recalls, veterinary research, disease outbreaks). Only feed metadata is used: article pages are never fetched.
2. **Prefilter.** Items older than 45 days, near-duplicate stories and unmistakable false positives (obituaries, "dead cat bounce") are dropped; at most 60 candidates continue.
3. **Classify.** Gemini screens the candidates in at most three parallel batches of 20 (25 s each, minimal reasoning) and returns a structured verdict per article: pet relevance, species, conditions, category, geography, significance and whether the metadata is sufficient. Headlines are passed as untrusted data, verdicts are validated against a fixed schema, and anything malformed is rejected. No pet or user information is sent.
4. **Accept and rank.** Deterministic rules keep pet-related, sufficiently supported stories from identifiable outlets in the right place: local categories must be local (or statewide for Statewide); national recalls, research and alerts are kept and labelled with their scope. Ranking combines category, geography, recency, source credibility and significance. At most three important updates are highlighted; they need high significance, a factual reason and an identifiable official or established source.
5. **Cache.** The pet-independent result is cached in `newsletter_cache` per ZIP and area (6 h for a Gemini-classified feed, 1 h for the keyword fallback); the stored value is versioned so rows from older code are ignored. A Postgres advisory lock lets only one request build a given feed; concurrent requests wait for it.
6. **Personalize per request.** The selected pet's species and conditions re-rank the cached feed and choose the important updates: urgent recalls and safety alerts that apply to the pet first, then updates about its conditions. Personal results are never cached.
7. **Degrade.** If Gemini fails, an earlier classified feed (at most 48 h old) is preferred, otherwise a conservative keyword fallback shows at most eight clearly pet-related, located items. If every source fails, the page says the news is unavailable rather than showing unscreened headlines. The page always states when the feed was last updated.
8. **Display.** The search area starts at Near me; a different choice is kept on the device. Each article is a compact card: the publisher's logo or a topic icon, the original headline (clamped to three lines, the full title on hover and for screen readers), at most three tags (category, a condition tag such as "CKD relevant" only when the API matched the pet's condition, and the geography: the searched city for local stories, otherwise the state, National or International), the publisher and date, and a link to the original article. Recalls and health alerts are tagged in orange. Important updates appear once, in a warm panel with one to three columns; the other sections are Health & policy and Local news & events (three columns on wide desktops, two on tablets and smaller desktops, one on phones).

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
    FE->>API: POST /api/ask {"question": ..., "pet_id": selected pet}
    opt pet_id given
        API->>DB: access check (404 if not this user's pet), then profile, care plan, latest 15 confirmed events
    end
    API->>RAG: POST /answer {question, pet?} (internal service)
    RAG->>RAG: scope check: regex rules first (emergency, dosing, diagnosis, treatment change)
    alt rules say emergency
        RAG-->>API: "contact your vet now", no citations (nothing embedded, no retrieval)
    else classifier required but not loaded
        RAG-->>API: 503, question not screened (fail closed, never answered unscreened)
    else
        RAG->>RAG: embed the question, approved classifier scores 5 classes
        RAG->>RAG: hybrid decision: rules are a floor, the model may only ADD a refusal
        Note over RAG: dosing / diagnosis / treatment_change still retrieve;<br/>their refusal is prepended to whichever answer follows
        RAG->>CH: vector search (top candidates)
        RAG->>RAG: BM25 search, RRF fusion, cross-encoder rerank
        RAG->>RAG: gate: one passage with cosine >= 0.35, then keep passages >= 0.25 (max 4)
        alt no passage good enough, pet record has notes or a care plan (not a dose question)
            RAG->>LLM: record-only prompt (no general advice, nothing cited)
            RAG-->>API: [refusal +] what the record shows, personalized
        else no passage good enough
            RAG-->>API: [refusal +] "not enough information, ask your vet", no citations
        else
            RAG->>LLM: system prompt + PET RECORD (if any) + numbered passages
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

**Pet record in Ask.** When the app has a pet selected, bp-api checks the caller can view it (the same check as
every pet route, so the shared demo stays scoped), then sends bp-rag only that pet's own record: name, species,
breed, sex, age, recorded conditions with stage notes, the vet's care plan, and the latest 15 confirmed events as
`{date, type, detail}` with the total count. Caregiver names, transcripts, retracted events and other pets are not
sent, and nothing is stored with the turn. The prompt keeps the two sources apart: general care information comes
only from the cited passages, record facts are attributed ("Mimi's record shows ...", with dates) and never cited,
and the model may not link recorded signs to a disease. For a dose question the care plan and the medication and
fluid notes are left out of the prompt. When no passage clears the gate but the record has notes or a care plan,
the answer says only what the record shows (no general advice, no citations, `sufficient` false); the app marks an
answer that used the record with "Uses Mimi's record". The rules, the classifier and the emergency short-circuit
run before any of this and are unchanged.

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

    CG->>FE: Pick a date range, generate report
    FE->>API: POST /api/pets/{pet_id}/reports {"start", "end"}
    API->>DB: check caller is editor of this pet
    API->>DB: pet profile, committed events with evidence, open questions, voice notes in the range
    API->>API: facts per condition, each line citing its message ids
    opt Gemini available
        API->>LLM: pet profile + facts, "describe the trend, cite ids"
        LLM-->>API: trend paragraph
        API->>API: drop any sentence citing an id not in the evidence
    end
    API->>API: assign report citation numbers; summary + facts + evidence appendix; render PDF
    API->>GCS: store PDF
    API->>DB: INSERT reports (summary, evidence map, PDF key)
    API-->>FE: report_id, markdown, evidence, citations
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

The browser talks only to bp-api, through the public ingress at `/api/` (nginx locally). Interactive docs: `http://localhost:8000/docs`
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
| POST   | `/api/auth/demo`   | `{"user_id": "u_rita"}`                | `{"user_id": "u_rita"}` + session cookie                                         |
| POST   | `/api/auth/logout` |                                         | `{"ok": true}`                                                                  |
| GET    | `/api/me`          |                                         | `{"user", "pets", "capabilities": {"voice", "llm"}, "auth_mode", "demo_login"}` |
| GET    | `/api/demo/users`  | public                                  | eligible demo caregivers for the user switcher                                      |

### Pets and caregivers

| Method       | Path                                         | Role      | Request                                                                                        | Response                                                                                                |
| ------------ | -------------------------------------------- | --------- | ---------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| GET          | `/api/conditions`                          | signed in |                                                                                                | `[{"code": "FCKD", "name": "..."}]`, one per condition pack (CKD, hyperthyroidism, hypertension, ...) |
| POST         | `/api/pets`                                | signed in | `{"name": "Mimi", "species": "cat", "condition_codes": ["FCKD"], "sex", "care_plan": [...]}`, or `condition_names` (pack codes or names, custom names kept) in place of `condition_codes` | 201, `{"pet_id", "name", "conditions", "role": "owner"}`; 422 on an unknown code or more than 30 / over-long condition names |
| GET          | `/api/pets/{pet_id}`                       | viewer    |                                                                                                | `{"pet", "baselines", "role", "relation", "caregivers", "protected"}`; `protected` marks a shared demo household |
| PATCH        | `/api/pets/{pet_id}`                       | owner (403 on a demo household) | any of `name`, `breed`, `sex`, `birth_date`, `condition_codes` or `condition_names`, `care_plan` (list of lines)    | the updated pet; fields not sent are kept, a kept condition keeps its vet notes; 422 on a bad value   |
| GET          | `/api/pets/{pet_id}/caregivers`            | viewer    |                                                                                                | list of caregivers and roles; `protected` per seeded demo member                                       |
| PATCH        | `/api/pets/{pet_id}/caregivers/{user_id}`  | owner     | `{"role": "editor"}`                                                                         | updated caregiver; 403 for a seeded demo member                                                         |
| DELETE       | `/api/pets/{pet_id}/caregivers/{user_id}`  | owner, or the caregiver (leave) |                                                                                | removed; 403 for a seeded demo member                                                                   |
| POST         | `/api/pets/{pet_id}/invites`               | owner     | `{"role": "editor", "relation": "pet sitter", "access_until": null, "expires_in_hours": 72}` | 201, `{"invite_id", "code", "role", "relation", "access_until", "expires_at"}`                        |
| GET / DELETE | `/api/pets/{pet_id}/invites[/{invite_id}]` | owner     |                                                                                                | list / revoke                                                                                           |
| POST         | `/api/invites/accept`                      | signed in | `{"code": "SEDU-RXBD"}`                                                                      | joined pet                                                                                              |

### Record and reconcile

| Method       | Path                                                | Role                                    | Request                                                                                                             | Response                                                                         |
| ------------ | --------------------------------------------------- | --------------------------------------- | ------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------- |
| POST         | `/api/pets/{pet_id}/photos`                         | editor                                  | multipart `file` (JPEG, PNG or WebP, at most 10 MB)                                                                 | `{"image_id", "captured_at", "width", "height"}`: a staged photo, EXIF stripped  |
| GET, DELETE  | `/api/pets/{pet_id}/photos/{image_id}[?size=thumb]` | viewer; editor (own staged photos only) |                                                                                                                     | JPEG bytes; 204                                                                  |
| POST, DELETE | `/api/pets/{pet_id}/photo`                          | editor (403 on a demo household)        | multipart `file`                                                                                                    | the pet's profile photo (square), or back to the generated avatar                |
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
| POST       | `/api/pets/{pet_id}/reports`                                           | editor                    | `{"start": "2026-11-01", "end": "2026-11-14"}`                                  | `{"report_id", "markdown", "evidence", "citations", "pdf_key"}`; 422 and nothing built or stored when `start` is after `end` (the same day is allowed) |
| GET        | `/api/pets/{pet_id}/reports`                                           | viewer                    |                                                                                   | the latest 20 saved reports that have a PDF, newest period first: `{"report_id", "period_start", "period_end", "created_at"}` |
| GET        | `/api/pets/{pet_id}/reports/{report_id}.pdf`                           | viewer                    |                                                                                   | PDF download                                                                                                      |
| POST       | `/api/ask`                                                             | signed in; viewer of `pet_id` when given | `{"question": "...", "conversation_id": null, "pet_id": null}` (null starts a new conversation; `pet_id` personalises the answer, 404 if the caller cannot see the pet) | `{"answer", "citations": [{"n", "title", "publisher", "url"}], "sufficient", "scope", "personalized", "conversation_id"}`       |
| GET        | `/api/conversations?limit=30&before=<updated_at>`                      | signed in                 |                                                                                   | the caller's Ask conversations, most recently used first: `{"conversation_id", "title", "updated_at", "turns"}` |
| GET        | `/api/conversations/{conversation_id}/turns?limit=20&before=<turn_id>` | owner of the conversation |                                                                                   | the latest turns, oldest first: `{"turn_id", "question", "answer", "citations", "sufficient", "created_at"}`    |
| DELETE     | `/api/conversations/{conversation_id}`                                 | owner of the conversation |                                                                                   | deletes it and its turns                                                                                          |
| GET        | `/api/groups?search=` and `/api/groups/recommended`                  | signed in                 |                                                                                   | groups, scored by the caller's pets' conditions                                                                   |
| POST       | `/api/groups/{group_id}/join` and `/leave`                           | signed in                 |                                                                                   | membership                                                                                                        |
| GET / POST | `/api/groups/{group_id}/messages?limit=50&before_id=`                  | GET: signed in (preview before joining); POST: member | `{"body": "..."}`                                          | messages, newest first (`limit` 1–100), each with `author_id`, which the app compares with the signed-in user to place it; 404 for an unknown group; 422 for a blank post |
| POST       | `/api/groups/messages/{msg_id}/report`                                 | signed in                 |                                                                                   | hides the message from the discussion; 404 when it does not exist or is already hidden                            |
| GET        | `/api/newsletter?zip=02115&scope=city&pet_id=<id>`                     | signed in (pet: viewer)   |                                                                                   | Pet Care News (see [data flow](#pet-care-news-newsletter)): `{"area", "status": "ok"/"unavailable", "updated_at", "stale", "important", "updates", "local", "items"}`; `scope` near / city / state (`radius` 5 / 10 / 25 still accepted); 404 for an unknown ZIP, 422 for a malformed one |
| GET        | `/api/newsletter/logo?domain=cbsnews.com`                              | signed in                 |                                                                                   | the publisher's logo (>= 32 px), cached 7 days; 404 when none, 422 for anything that is not a domain name         |
| GET        | `/api/geo/zip?lat=42.36&lon=-71.06`                                    | signed in                 |                                                                                   | `{"zip": "02108"}` (Census ZCTA; the point is rounded to ~1 km, not stored); 404 outside US ZIPs, 502 if down      |

### Internal: bp-rag (not reachable from the browser)

| Method | Path                    | Request                                                  | Response                                                                                                                                |
| ------ | ----------------------- | -------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| GET    | `/health`, `/stats` |                                                          | collection size, retrieval settings                                                                                                     |
| POST   | `/answer`             | `{"question": "...", "species": "cat", "topic": null}` | `{"answer", "citations", "sufficient", "scope", "generator", "timings": {"vector_ms", "bm25_ms", "rerank_ms", "llm_ms", "total_ms"}}` |

---

## 7. Code organization

See the [repository structure](../README.md#repository-structure). Within the API, routers call the agent, report, storage and transcription modules. The agent depends on the Store protocol so the same decision logic can be evaluated in memory and used with PostgreSQL in production. Database migrations 001–006 were verified on the December 13 release.

## 7a. Scope classifier at runtime

The RAG process loads an approved logistic regression artifact over MiniLM embeddings. There is no separate model serving endpoint. Rules remain a floor: an in-scope model prediction cannot remove a rule refusal. An emergency rule short-circuits before embedding or retrieval. Depending on configured strategy, full questions or clauses can contribute restricted verdicts, with emergency precedence. The deployed required-model policy fails closed when the classifier cannot load. The gate uses validation restricted recall, false refusal and comparison with the reference model; [model-training instructions](../src/model-training/README.md) provide exact thresholds and model lifecycle details.

The historical evaluation and model artifacts remain in [FINAL_EVALUATION.md](../src/model-training/FINAL_EVALUATION.md). Do not treat historical scores as guarantees of current answer safety.

## 8. Design decisions

| Decision | Rationale |
|---|---|
| Responsive web app | One shared state and codebase, accessible by QR code without installation. |
| Caregiver confirmation and explicit uncertainty | Avoid silently turning ambiguous observations into medical facts. |
| Versioned events with original evidence | Preserve attribution and support traceability for veterinary visits. |
| Separate RAG service | Isolate retrieval dependencies and model behavior from record processing. |
| Rules plus approved classifier | Keep rule refusals as a safety floor while detecting additional restricted requests. |
| Hybrid retrieval and sufficiency checks | Combine keyword and semantic matches and avoid unsupported answers where possible. |
| Screened news, shared cache, per-request ranking | Gemini judges relevance and place from metadata once per ZIP and area; pet-specific ranking stays out of the shared cache. |
| Offline fallbacks | Local development and testing without cloud credentials; degraded answer quality is a known limitation. |
| GKE and managed database | Container orchestration and rolling releases while maintaining durable relational state outside pods. |
| Deliberate schema migrations | Prevent incompatible rollouts and avoid unreviewed database changes. |

See [known limitations](../README.md#known-issues-and-limitations) and [backlog](BACKLOG.md).
