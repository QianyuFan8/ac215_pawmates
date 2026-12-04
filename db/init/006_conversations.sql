-- Ask BetterPaws conversations (app/routers/misc.py). Idempotent: seed.apply_schema re-runs 003+ on every seed.
--
-- A conversation groups a user's Ask turns so the app can list past chats, reopen one and start a new one.
-- Each question is still answered on its own by bp-rag; the grouping is for the user, not for the model.

CREATE TABLE IF NOT EXISTS conversations (
    conversation_id TEXT PRIMARY KEY,                -- 'c_' + 16 hex chars
    user_id         TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    title           TEXT NOT NULL,                   -- the first question, cut to 60 characters
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()   -- time of the latest turn; the list is sorted by it
);
CREATE INDEX IF NOT EXISTS ix_conversations_user ON conversations(user_id, updated_at DESC);

ALTER TABLE chat_turns ADD COLUMN IF NOT EXISTS conversation_id TEXT
    REFERENCES conversations(conversation_id) ON DELETE CASCADE;
CREATE INDEX IF NOT EXISTS ix_chat_turns_conversation ON chat_turns(conversation_id, turn_id);

-- Turns asked before conversations existed: one "Earlier questions" conversation per user, so they stay visible.
-- Only rows that are still unassigned are touched, so a re-run changes nothing.
INSERT INTO conversations(conversation_id, user_id, title, created_at, updated_at)
SELECT 'c_legacy_' || user_id, user_id, 'Earlier questions', min(created_at), max(created_at)
FROM chat_turns WHERE conversation_id IS NULL
GROUP BY user_id
ON CONFLICT (conversation_id) DO NOTHING;

UPDATE chat_turns SET conversation_id = 'c_legacy_' || user_id WHERE conversation_id IS NULL;
