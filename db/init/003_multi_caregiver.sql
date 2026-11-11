-- 003: many pets per person, many caregivers per pet (Owner / Editor / Viewer).
-- Idempotent: runs on a fresh volume (docker-entrypoint-initdb.d) and again on every case-ingest
-- (app/scripts/seed.py apply_schema), so an existing database is migrated in place.

-- Personas are the seeded support-group members: real rows so group membership can use user_id,
-- but never offered as an identity in the demo user switcher.
ALTER TABLE users ADD COLUMN IF NOT EXISTS is_persona BOOLEAN NOT NULL DEFAULT FALSE;

-- ---------------------------------------------------------------- caregivers
CREATE TABLE IF NOT EXISTS pet_caregivers (
    pet_id       TEXT NOT NULL REFERENCES pets(pet_id),
    user_id      TEXT NOT NULL REFERENCES users(user_id),
    role         TEXT NOT NULL CHECK (role IN ('owner','editor','viewer')),
    relation     TEXT,                    -- "owner", "partner", "pet sitter" ... shown in the UI and in conflict questions
    invited_by   TEXT REFERENCES users(user_id),
    valid_until  TIMESTAMPTZ,             -- temporary caregivers lose access after this moment (NULL = no end)
    status       TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','revoked')),
    created_at   TIMESTAMPTZ DEFAULT now(),
    PRIMARY KEY (pet_id, user_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_one_owner_per_pet ON pet_caregivers(pet_id) WHERE role = 'owner' AND status = 'active';
CREATE INDEX IF NOT EXISTS ix_caregivers_user ON pet_caregivers(user_id) WHERE status = 'active';

-- every existing pet keeps its owner
INSERT INTO pet_caregivers(pet_id, user_id, role, relation)
SELECT pet_id, owner_id, 'owner', 'owner' FROM pets
ON CONFLICT (pet_id, user_id) DO NOTHING;

-- one-time invite codes (only the sha256 is stored; the owner sees the code once)
CREATE TABLE IF NOT EXISTS pet_invites (
    invite_id    TEXT PRIMARY KEY,
    pet_id       TEXT NOT NULL REFERENCES pets(pet_id),
    role         TEXT NOT NULL CHECK (role IN ('editor','viewer')),
    relation     TEXT,
    code_sha256  TEXT NOT NULL UNIQUE,
    created_by   TEXT NOT NULL REFERENCES users(user_id),
    access_until TIMESTAMPTZ,             -- copied to pet_caregivers.valid_until on accept (temporary caregiver)
    expires_at   TIMESTAMPTZ NOT NULL,    -- the code itself stops working
    accepted_by  TEXT REFERENCES users(user_id),
    accepted_at  TIMESTAMPTZ,
    revoked      BOOLEAN NOT NULL DEFAULT FALSE,
    created_at   TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_invites_pet ON pet_invites(pet_id) WHERE accepted_by IS NULL AND NOT revoked;

-- ---------------------------------------------------------------- who changed what
ALTER TABLE event_versions ADD COLUMN IF NOT EXISTS changed_by TEXT REFERENCES users(user_id);
UPDATE event_versions v SET changed_by = m.user_id
  FROM messages m WHERE v.changed_by IS NULL AND m.message_id = v.source_message_id;

-- pending actions: which pet, who should answer, which event version the proposal was made against
ALTER TABLE pending_actions ADD COLUMN IF NOT EXISTS pet_id TEXT REFERENCES pets(pet_id);
ALTER TABLE pending_actions ADD COLUMN IF NOT EXISTS assignees TEXT[] NOT NULL DEFAULT '{}';   -- empty = the note's author (+ owner)
ALTER TABLE pending_actions ADD COLUMN IF NOT EXISTS target_version INT;
ALTER TABLE pending_actions ADD COLUMN IF NOT EXISTS resolved_by TEXT REFERENCES users(user_id);
UPDATE pending_actions p SET pet_id = m.pet_id FROM messages m WHERE p.pet_id IS NULL AND m.message_id = p.message_id;
CREATE INDEX IF NOT EXISTS ix_pending_pet_open ON pending_actions(pet_id) WHERE state = 'open';

-- ---------------------------------------------------------------- support groups keyed by user
-- Old rows: a member is the real user when is_self, else a seeded persona; a post is the real user's when
-- that user is_self in the group, else the persona's. Personas get their own ids, so a persona never merges
-- with a real user who happens to share a first name (case10's owner is also a "Jordan").
ALTER TABLE group_messages ADD COLUMN IF NOT EXISTS author_id TEXT REFERENCES users(user_id);

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                 WHERE table_name = 'group_members' AND column_name = 'user_id') THEN
    INSERT INTO users(user_id, display_name, is_persona)
    SELECT DISTINCT 'u_persona_' || lower(regexp_replace(n, '[^A-Za-z0-9]+', '_', 'g')), n, TRUE
    FROM (SELECT member_name AS n FROM group_members WHERE NOT is_self
          UNION
          SELECT gm.author FROM group_messages gm
          WHERE NOT EXISTS (SELECT 1 FROM group_members s WHERE s.group_id = gm.group_id
                            AND s.is_self AND s.member_name = gm.author)) names
    ON CONFLICT (user_id) DO NOTHING;

    ALTER TABLE group_members ADD COLUMN user_id TEXT REFERENCES users(user_id);
    UPDATE group_members g SET user_id = CASE WHEN g.is_self
        THEN (SELECT u.user_id FROM users u WHERE u.display_name = g.member_name AND NOT u.is_persona
              ORDER BY u.user_id LIMIT 1)
        ELSE 'u_persona_' || lower(regexp_replace(g.member_name, '[^A-Za-z0-9]+', '_', 'g')) END;
    UPDATE group_messages gm SET author_id = CASE
        WHEN EXISTS (SELECT 1 FROM group_members s WHERE s.group_id = gm.group_id AND s.is_self AND s.member_name = gm.author)
        THEN (SELECT s.user_id FROM group_members s WHERE s.group_id = gm.group_id AND s.is_self AND s.member_name = gm.author LIMIT 1)
        ELSE 'u_persona_' || lower(regexp_replace(gm.author, '[^A-Za-z0-9]+', '_', 'g')) END
    WHERE author_id IS NULL;

    DELETE FROM group_members WHERE user_id IS NULL;
    ALTER TABLE group_members DROP CONSTRAINT group_members_pkey;
    ALTER TABLE group_members ALTER COLUMN user_id SET NOT NULL;
    ALTER TABLE group_members ADD PRIMARY KEY (group_id, user_id);
    ALTER TABLE group_members ALTER COLUMN member_name DROP NOT NULL;   -- kept for old readers, no longer the key
  END IF;
END $$;
