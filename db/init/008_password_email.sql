ALTER TABLE password_credentials ADD COLUMN IF NOT EXISTS email TEXT;

-- Keep the previous usernames available to the preceding release during rollout.
-- Existing credentials retain their user IDs, salts, hashes and lockout counters.
UPDATE password_credentials
SET email = username || CASE
    WHEN (username, user_id) IN (('demo_rita', 'u_rita'), ('demo_dan', 'u_dan'), ('demo_mia', 'u_mia'))
        THEN '@betterpaws.com'
    ELSE '@legacy.betterpaws.example'
END
WHERE email IS NULL;

CREATE UNIQUE INDEX IF NOT EXISTS ux_password_credentials_email ON password_credentials(email);
