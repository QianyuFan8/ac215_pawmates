"""Write-once raw audio on GCS: identical re-uploads are a no-op, different bytes are refused. No GCP needed."""
import hashlib

import pytest
from google.api_core.exceptions import PreconditionFailed

from app import config, storage


class FakeBlob:
    def __init__(self, store, key):
        self.store, self.key, self.metadata = store, key, None

    def upload_from_string(self, data, content_type=None, if_generation_match=None):
        if if_generation_match == 0 and self.key in self.store:
            raise PreconditionFailed("object exists")
        self.store[self.key] = (data, dict(self.metadata or {}))

    def download_as_bytes(self):
        return self.store[self.key][0]


class FakeBucket:
    def __init__(self, store):
        self.store = store

    def blob(self, key):
        return FakeBlob(self.store, key)

    def get_blob(self, key):
        if key not in self.store:
            return None
        b = FakeBlob(self.store, key)
        b.metadata = self.store[key][1]
        return b


class FakeClient:
    def __init__(self):
        self.store = {}

    def bucket(self, name):
        return FakeBucket(self.store)


@pytest.fixture
def gcs(monkeypatch):
    client = FakeClient()
    monkeypatch.setattr(config, "STORAGE_BACKEND", "gcs")
    monkeypatch.setattr(storage, "_gcs", lambda: client)
    return client


def test_reuploading_the_same_audio_is_a_no_op(gcs):
    sha = storage.put_bytes("b", "audio/m01.wav", b"RIFF-same", "audio/wav")
    assert storage.put_bytes("b", "audio/m01.wav", b"RIFF-same", "audio/wav") == sha
    assert sha == hashlib.sha256(b"RIFF-same").hexdigest()


def test_different_audio_at_the_same_key_is_refused(gcs):
    storage.put_bytes("b", "audio/m01.wav", b"RIFF-original", "audio/wav")
    with pytest.raises(FileExistsError):
        storage.put_bytes("b", "audio/m01.wav", b"RIFF-other", "audio/wav")
    assert gcs.store["audio/m01.wav"][0] == b"RIFF-original"      # evidence is untouched


def test_stored_object_without_sha_metadata_is_compared_by_content(gcs):
    gcs.store["audio/m02.wav"] = (b"RIFF-legacy", {})               # uploaded before sha256 metadata existed
    storage.put_bytes("b", "audio/m02.wav", b"RIFF-legacy", "audio/wav")
    with pytest.raises(FileExistsError):
        storage.put_bytes("b", "audio/m02.wav", b"RIFF-changed", "audio/wav")
