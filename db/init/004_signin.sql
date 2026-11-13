-- Real sign-in (AUTH_MODE=google, app/signin.py). Idempotent: seed.apply_schema re-runs 003+ on every seed.
--
-- A person signs in with Google; their Google account (provider + subject, the stable `sub` claim - never the
-- email, which can change) maps to exactly one users row, created at the first sign-in. The seeded demo
-- caregivers (Rita, Dan, Leo, ...) have no identity: they stay reachable through the demo sign-in, which only
-- ever accepts users with is_demo, so nobody can sign in as a real person that way.

ALTER TABLE users ADD COLUMN IF NOT EXISTS email   TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS is_demo BOOLEAN NOT NULL DEFAULT FALSE;

CREATE TABLE IF NOT EXISTS user_identities (
    provider       TEXT NOT NULL,                 -- 'google'
    subject        TEXT NOT NULL,                 -- the provider's stable user id (Google: sub)
    user_id        TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    email          TEXT,                          -- as last seen, for the people managing the deployment
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_login_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (provider, subject)
);
CREATE INDEX IF NOT EXISTS ix_user_identities_user ON user_identities(user_id);

-- Everyone who existed before real sign-in was seeded demo data. Backfilled only while nobody has signed in
-- yet, so a later re-run can never turn a real account into a demo one (the seed marks the users it creates).
UPDATE users SET is_demo = TRUE
WHERE NOT is_persona AND NOT is_demo AND NOT EXISTS (SELECT 1 FROM user_identities);
