-- Photos (proposal: "optional photo attachment", reports with "associated photographs"). Idempotent.
--
-- A photo is an attachment to a message, not a modality of its own: it reaches events through event_evidence
-- (event -> message -> photos), so duplicates, corrections and version history carry it with no extra logic.
-- The bytes live in object storage under photos/pets/{pet_id}/... (re-encoded JPEG, EXIF stripped, so no GPS);
-- this table stores the keys, a sha256, and the capture time read from EXIF before it was stripped.
--   message_id NULL + kind 'observation' -> staged: uploaded, not yet sent with a note
--   kind 'profile'                       -> the pet's profile photo (pets.photo_id points at the current one)

CREATE TABLE IF NOT EXISTS image_files (
    image_id      TEXT PRIMARY KEY,
    pet_id        TEXT NOT NULL REFERENCES pets(pet_id),
    uploaded_by   TEXT NOT NULL REFERENCES users(user_id),
    message_id    TEXT REFERENCES messages(message_id),
    kind          TEXT NOT NULL DEFAULT 'observation' CHECK (kind IN ('observation','profile')),
    bucket        TEXT NOT NULL,
    object_key    TEXT NOT NULL UNIQUE,
    thumb_key     TEXT NOT NULL,
    content_type  TEXT NOT NULL DEFAULT 'image/jpeg',
    sha256        TEXT NOT NULL,
    width         INT,
    height        INT,
    size_bytes    BIGINT,
    captured_at   TIMESTAMPTZ,                -- EXIF DateTimeOriginal when the camera recorded one
    uploaded_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_images_message ON image_files(message_id);
CREATE INDEX IF NOT EXISTS ix_images_pet ON image_files(pet_id, uploaded_at DESC);

ALTER TABLE pets ADD COLUMN IF NOT EXISTS photo_id TEXT REFERENCES image_files(image_id);
