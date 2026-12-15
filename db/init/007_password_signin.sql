CREATE TABLE IF NOT EXISTS password_credentials (
    username      TEXT PRIMARY KEY CHECK (username ~ '^[a-z0-9_]{3,32}$'),
    user_id       TEXT NOT NULL UNIQUE REFERENCES users(user_id) ON DELETE CASCADE,
    salt          BYTEA NOT NULL,
    password_hash BYTEA NOT NULL,
    failures      INTEGER NOT NULL DEFAULT 0,
    attempt_until TIMESTAMPTZ
);
