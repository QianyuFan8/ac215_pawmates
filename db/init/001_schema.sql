-- BetterPaws Lite schema (PostgreSQL 16). Single user, no images.
-- Raw audio bytes live in Google Cloud Storage; this DB stores only the bucket, object key + sha256.

CREATE TABLE users (
    user_id       TEXT PRIMARY KEY,
    display_name  TEXT NOT NULL,
    zip_code      TEXT,
    interests     TEXT[] DEFAULT '{}',
    created_at    TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE pets (
    pet_id        TEXT PRIMARY KEY,
    owner_id      TEXT NOT NULL REFERENCES users(user_id),
    name          TEXT NOT NULL,
    species       TEXT NOT NULL DEFAULT 'cat',
    breed         TEXT,
    sex           TEXT,
    birth_date    DATE,
    conditions    JSONB DEFAULT '[]',      -- [{name, code, diagnosed_on, stage_note}]
    care_plan     JSONB DEFAULT '[]',
    created_at    TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE baseline_measurements (
    id            BIGSERIAL PRIMARY KEY,
    pet_id        TEXT NOT NULL REFERENCES pets(pet_id),
    m_type        TEXT NOT NULL,           -- weight, creatinine ...
    value         NUMERIC NOT NULL,
    unit          TEXT NOT NULL,
    measured_on   DATE NOT NULL,
    source        TEXT
);

-- Raw audio pointer (bytes in Cloud Storage: gs://<bucket>/<object_key>)
CREATE TABLE audio_files (
    audio_id      TEXT PRIMARY KEY,
    bucket        TEXT NOT NULL,
    object_key    TEXT NOT NULL UNIQUE,    -- pets/{pet_id}/audio/{yyyy}/{mm}/{message_id}.wav
    content_type  TEXT NOT NULL DEFAULT 'audio/wav',
    sha256        TEXT NOT NULL,
    duration_s    NUMERIC,
    sample_rate   INT,
    size_bytes    BIGINT,
    uploaded_at   TIMESTAMPTZ DEFAULT now()
);

-- Every caregiver input (voice or text) = one message
CREATE TABLE messages (
    message_id    TEXT PRIMARY KEY,
    pet_id        TEXT NOT NULL REFERENCES pets(pet_id),
    user_id       TEXT NOT NULL REFERENCES users(user_id),
    submitted_at  TIMESTAMPTZ NOT NULL,
    modality      TEXT NOT NULL CHECK (modality IN ('audio','text')),
    audio_id      TEXT REFERENCES audio_files(audio_id),
    transcript    TEXT,                    -- ASR output or typed text
    asr_model     TEXT,
    asr_confidence NUMERIC,
    reply_to      TEXT REFERENCES messages(message_id),   -- answer to a clarification
    status        TEXT NOT NULL DEFAULT 'received'
                  CHECK (status IN ('received','transcribed','processed','needs_clarification','needs_confirmation','done','query')),
    created_at    TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX ix_messages_pet_time ON messages(pet_id, submitted_at DESC);

-- Current state of each observed event (one row per real-world episode)
CREATE TABLE events (
    event_id        TEXT PRIMARY KEY,
    pet_id          TEXT NOT NULL REFERENCES pets(pet_id),
    event_type      TEXT NOT NULL,         -- vomiting | appetite | urination | water_intake | weight | fluid_therapy | medication | stool | behavior | other
    occurred_start  TIMESTAMPTZ,
    occurred_end    TIMESTAMPTZ,
    time_certainty  TEXT NOT NULL DEFAULT 'approx'
                    CHECK (time_certainty IN ('exact','approx','part_of_day','window','day','ambiguous')),
    time_text       TEXT,
    attributes      JSONB NOT NULL DEFAULT '{}',
    uncertain_fields TEXT[] DEFAULT '{}',
    status          TEXT NOT NULL DEFAULT 'confirmed' CHECK (status IN ('confirmed','retracted')),
    current_version INT NOT NULL DEFAULT 1,
    created_at      TIMESTAMPTZ DEFAULT now(),
    updated_at      TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX ix_events_pet_type_time ON events(pet_id, event_type, occurred_start DESC);

-- Append-only version history ("what did we know on date X?")
CREATE TABLE event_versions (
    event_id        TEXT NOT NULL REFERENCES events(event_id),
    version         INT NOT NULL,
    snapshot        JSONB NOT NULL,        -- full event row at this version
    change_type     TEXT NOT NULL CHECK (change_type IN ('create','supplement','correction','conflict_resolution','retract')),
    changed_fields  TEXT[] DEFAULT '{}',
    source_message_id TEXT REFERENCES messages(message_id),
    valid_from      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (event_id, version)
);

-- Evidence: which messages support which event, and how
CREATE TABLE event_evidence (
    event_id      TEXT NOT NULL REFERENCES events(event_id),
    message_id    TEXT NOT NULL REFERENCES messages(message_id),
    relation      TEXT NOT NULL CHECK (relation IN ('new','duplicate','supplement','correction','conflict','clarification')),
    quote         TEXT,                    -- span of transcript used
    PRIMARY KEY (event_id, message_id)
);

-- Agent proposals waiting for the user (clarification / confirmation / conflict)
CREATE TABLE pending_actions (
    pending_id    BIGSERIAL PRIMARY KEY,
    message_id    TEXT NOT NULL REFERENCES messages(message_id),
    kind          TEXT NOT NULL CHECK (kind IN ('clarify','confirm','conflict')),
    decision      TEXT NOT NULL,           -- new | duplicate | supplement | correction | conflict | clarify
    target_event_id TEXT REFERENCES events(event_id),
    candidate     JSONB NOT NULL,          -- extracted event fields
    question      TEXT,
    options       JSONB DEFAULT '[]',
    state         TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open','resolved','dismissed')),
    resolution    JSONB,
    created_at    TIMESTAMPTZ DEFAULT now(),
    resolved_at   TIMESTAMPTZ
);
CREATE INDEX ix_pending_open ON pending_actions(state) WHERE state = 'open';

-- Visit reports (PDF bytes in Cloud Storage)
CREATE TABLE reports (
    report_id     TEXT PRIMARY KEY,
    pet_id        TEXT NOT NULL REFERENCES pets(pet_id),
    period_start  DATE NOT NULL,
    period_end    DATE NOT NULL,
    summary_md    TEXT NOT NULL,
    evidence_map  JSONB NOT NULL,          -- sentence -> [message_ids]
    pdf_bucket    TEXT,
    pdf_key       TEXT,
    created_at    TIMESTAMPTZ DEFAULT now()
);

-- RAG chat log (answers + cited chunk ids; KB itself lives in ChromaDB)
CREATE TABLE chat_turns (
    turn_id       BIGSERIAL PRIMARY KEY,
    user_id       TEXT NOT NULL REFERENCES users(user_id),
    question      TEXT NOT NULL,
    answer        TEXT NOT NULL,
    citations     JSONB DEFAULT '[]',
    sufficient    BOOLEAN,
    latency_ms    INT,
    created_at    TIMESTAMPTZ DEFAULT now()
);

-- Support groups (single real user; other members are seeded personas)
CREATE TABLE groups (
    group_id      TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    description   TEXT,
    species       TEXT,
    tags          TEXT[] NOT NULL DEFAULT '{}'
);
CREATE TABLE group_members (
    group_id      TEXT REFERENCES groups(group_id),
    member_name   TEXT NOT NULL,
    is_self       BOOLEAN DEFAULT FALSE,
    joined_at     TIMESTAMPTZ DEFAULT now(),
    PRIMARY KEY (group_id, member_name)
);
CREATE TABLE group_messages (
    id            BIGSERIAL PRIMARY KEY,
    group_id      TEXT REFERENCES groups(group_id),
    author        TEXT NOT NULL,
    body          TEXT NOT NULL,
    reported      BOOLEAN DEFAULT FALSE,
    created_at    TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX ix_group_messages ON group_messages(group_id, created_at DESC);

-- Newsletter cache
CREATE TABLE newsletter_cache (
    zip_code      TEXT NOT NULL,
    radius_mi     INT NOT NULL,
    fetched_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    items         JSONB NOT NULL,
    PRIMARY KEY (zip_code, radius_mi)
);
