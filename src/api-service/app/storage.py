"""Object storage for raw audio, photos, report PDFs and source care files.

STORAGE_BACKEND=gcs   -> Google Cloud Storage (Cloud Run + local dev with ADC)
STORAGE_BACKEND=local -> files under LOCAL_STORAGE_DIR (offline dev / tests, no GCP needed)

Key layout (same in both backends; one bucket gs://{GCS_BUCKET} by default)
  audio/pets/{pet_id}/{yyyy}/{mm}/{message_id}.{wav|webm|ogg}     raw voice notes (write-once)
  photos/pets/{pet_id}/{yyyy}/{mm}/{image_id}.jpg                photos (re-encoded JPEG, EXIF stripped; write-once)
  photos/pets/{pet_id}/{yyyy}/{mm}/thumbs/{image_id}.jpg         their thumbnails
  reports/pets/{pet_id}/{report_id}.pdf                          visit reports
  kb/docs/{doc_id}.md, snapshots/{id}/                           care sources (written by data-collector)
  dvc/                                                           DVC remote (dataset snapshots)
"""
import hashlib
import json
from pathlib import Path

from . import config

_client = None


def _gcs():
    global _client
    if _client is None:
        from google.cloud import storage as gcs
        _client = gcs.Client(project=config.GCP_PROJECT or None)
    return _client


def ensure_buckets():
    """Buckets are created by src/deployment/setup_gcp.sh on GCP; only the local backend creates folders."""
    if config.STORAGE_BACKEND == "local":
        for b in (config.GCS_BUCKET_AUDIO, config.GCS_BUCKET_FILES):
            (Path(config.LOCAL_STORAGE_DIR) / b).mkdir(parents=True, exist_ok=True)


def audio_key(pet_id: str, message_id: str, submitted_at, ext: str = "wav") -> str:
    return f"audio/pets/{pet_id}/{submitted_at:%Y}/{submitted_at:%m}/{message_id}.{ext}"


def photo_key(pet_id: str, image_id: str, at, thumb: bool = False) -> str:
    return f"photos/pets/{pet_id}/{at:%Y}/{at:%m}/{'thumbs/' if thumb else ''}{image_id}.jpg"


def uri(bucket: str, key: str) -> str:
    return f"gs://{bucket}/{key}" if config.STORAGE_BACKEND == "gcs" else f"file://{Path(config.LOCAL_STORAGE_DIR) / bucket / key}"


def put_bytes(bucket: str, key: str, data: bytes, content_type: str, metadata: dict | None = None) -> str:
    sha = hashlib.sha256(data).hexdigest()
    if config.STORAGE_BACKEND == "gcs":
        blob = _gcs().bucket(bucket).blob(key)
        blob.metadata = {"sha256": sha, **(metadata or {})}
        try:
            blob.upload_from_string(data, content_type=content_type, if_generation_match=0)  # never overwrite raw audio
        except Exception as e:
            from google.api_core.exceptions import PreconditionFailed
            if not isinstance(e, PreconditionFailed):
                raise
            _same_as_stored(bucket, key, sha)  # write-once: an identical re-upload is a no-op, a different one is an error
    else:
        p = Path(config.LOCAL_STORAGE_DIR) / bucket / key
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        p.with_suffix(p.suffix + ".meta.json").write_text(json.dumps({"content_type": content_type, "sha256": sha, **(metadata or {})}))
    return sha


def _same_as_stored(bucket: str, key: str, sha: str) -> None:
    """Re-ingesting the same file (e.g. rerunning the demo against the same bucket) must not fail; overwriting
    stored evidence with different bytes must. Compares the stored object's sha256 (metadata, else its bytes)."""
    blob = _gcs().bucket(bucket).get_blob(key)
    stored = (blob.metadata or {}).get("sha256") if blob else None
    if blob is not None and stored is None:
        stored = hashlib.sha256(blob.download_as_bytes()).hexdigest()
    if stored != sha:
        raise FileExistsError(f"gs://{bucket}/{key} already holds different content (write-once); not overwritten")


def get_bytes(bucket: str, key: str) -> bytes:
    if config.STORAGE_BACKEND == "gcs":
        return _gcs().bucket(bucket).blob(key).download_as_bytes()
    return (Path(config.LOCAL_STORAGE_DIR) / bucket / key).read_bytes()
