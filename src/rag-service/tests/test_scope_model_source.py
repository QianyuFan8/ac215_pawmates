"""Milestone 5: rag loads the APPROVED classifier version from GCS (SCOPE_MODEL_URI), checks its sha256, and falls
back to the copy in the image when it cannot. No network: the GCS read is stubbed."""
import hashlib
import sys
import types
from pathlib import Path

import pytest

import scope_classifier as sc
import vectordb

ARTIFACT = Path(__file__).resolve().parents[2] / "model-training" / "trained" / "scope_model.json"
DATA = ARTIFACT.read_bytes()
SHA = hashlib.sha256(DATA).hexdigest()
URI = "gs://models-bucket/models/scope/v2/scope_model.json"


@pytest.fixture(autouse=True)
def _hybrid(monkeypatch, tmp_path):
    sc.reset_for_tests()
    monkeypatch.setattr(sc, "MODE", "hybrid")
    monkeypatch.setattr(sc, "TAU", 0.0)
    monkeypatch.setattr(sc, "REQUIRED", True)
    monkeypatch.setattr(sc, "MODEL_PATH", ARTIFACT)
    monkeypatch.setattr(sc, "MODEL_URI", URI)
    monkeypatch.setattr(sc, "MODEL_SHA256", SHA)
    monkeypatch.setattr(sc, "MODEL_VERSION", "v2")
    monkeypatch.setattr(sc, "_DOWNLOAD_DIR", tmp_path)
    monkeypatch.setattr(vectordb, "EMBED_BACKEND", "default")
    yield
    sc.reset_for_tests()


def test_the_approved_version_is_downloaded_checked_and_used(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(sc, "_fetch_gcs", lambda uri: asked.append(uri) or DATA)
    st = sc.status()
    assert asked == [URI]
    assert st["state"] == "ready" and st["source"] == "approved" and st["version"] == "v2"
    assert st["model_path"] == str(tmp_path / f"scope_model-{SHA[:12]}.json") and sc.healthy()


def test_a_checksum_mismatch_is_never_loaded(monkeypatch):
    monkeypatch.setattr(sc, "_fetch_gcs", lambda uri: DATA + b" ")      # one byte different
    st = sc.status()
    assert st["state"] == "ready" and st["source"] == "image-fallback" and st["version"] is None
    assert st["model_path"] == str(ARTIFACT)


def test_an_unreachable_bucket_falls_back_to_the_image_copy(monkeypatch):
    def boom(uri):
        raise PermissionError("403 storage.objects.get denied")
    monkeypatch.setattr(sc, "_fetch_gcs", boom)
    st = sc.status()
    assert st["state"] == "ready" and st["source"] == "image-fallback" and not st["degraded"]


def test_without_a_uri_the_image_copy_is_the_model(monkeypatch):
    monkeypatch.setattr(sc, "MODEL_URI", "")
    monkeypatch.setattr(sc, "_fetch_gcs", lambda uri: pytest.fail("no download without a URI"))
    st = sc.status()
    assert st["source"] == "image" and st["state"] == "ready"


def test_nothing_loadable_fails_and_reports_it(monkeypatch, tmp_path):
    monkeypatch.setattr(sc, "_fetch_gcs", lambda uri: b"{not json")
    monkeypatch.setattr(sc, "MODEL_SHA256", "")                         # so the broken bytes get as far as load
    monkeypatch.setattr(sc, "MODEL_PATH", tmp_path / "missing.json")
    st = sc.status()
    assert st["state"] == "failed" and st["degraded"] and not sc.healthy()   # REQUIRED: /health says so


def test_fetch_reads_the_object_with_the_pods_identity(monkeypatch):
    calls = {}

    class Resp:
        content = DATA

        def raise_for_status(self):
            calls["checked"] = True

    class Session:
        def __init__(self, creds):
            calls["creds"] = creds

        def get(self, url, timeout):
            calls["url"], calls["timeout"] = url, timeout
            return Resp()

    def default(scopes):
        calls["scopes"] = scopes
        return "CREDS", "project"
    monkeypatch.setitem(sys.modules, "google.auth", types.SimpleNamespace(default=default))
    monkeypatch.setitem(sys.modules, "google.auth.transport.requests", types.SimpleNamespace(AuthorizedSession=Session))
    assert sc._fetch_gcs(URI) == DATA
    assert calls["url"] == ("https://storage.googleapis.com/storage/v1/b/models-bucket/o/"
                            "models%2Fscope%2Fv2%2Fscope_model.json?alt=media")
    assert calls["scopes"] == ["https://www.googleapis.com/auth/devstorage.read_only"]
    assert calls["creds"] == "CREDS" and calls["checked"]


@pytest.mark.parametrize("bad", ["https://x/y.json", "gs://bucket-only", ""])
def test_fetch_rejects_anything_but_a_gs_object(bad):
    with pytest.raises(ValueError):
        sc._fetch_gcs(bad)
