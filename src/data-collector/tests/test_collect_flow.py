"""The collector end to end on a temp folder: copy, validate, manifest, GCS upload and the full-text fetcher.

No network and no GCS: the storage client and trafilatura are replaced with fakes.
"""
import csv
import json
import sys
import types

import pytest

import collect
import fetch_full_text
from test_collect import GOOD

FIELDS = ["doc_id", "title", "publisher", "source_url", "topic", "species", "content_type", "file", "updated"]


def _row(doc_id):
    return {"doc_id": doc_id, "title": "Demo", "publisher": "Test", "source_url": f"https://example.org/{doc_id}",
            "topic": "hydration", "species": "cat", "content_type": "paraphrased_summary",
            "file": f"docs/{doc_id}.md", "updated": "2026-01-01"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A curated source folder with one valid page, a sources.csv and an artifacts folder."""
    src = tmp_path / "docs"
    src.mkdir()
    (src / "demo.md").write_text(GOOD)
    monkeypatch.setattr(collect, "KB_SOURCE_DIR", src)
    monkeypatch.setattr(collect, "ARTIFACTS", tmp_path / "artifacts")
    monkeypatch.setattr(collect, "MODE", "curated")
    monkeypatch.setattr(collect, "STORAGE_BACKEND", "local")
    return tmp_path


def _write_sources(path, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def test_collect_copies_valid_files_and_flags_missing_ones(env):
    out = env / "raw"
    (out / "stale.md").parent.mkdir(parents=True)
    (out / "stale.md").write_text("left over")              # the raw folder always equals exactly one snapshot
    files = collect.collect([_row("demo"), _row("gone")], out)
    assert not (out / "stale.md").exists()
    demo, gone = files
    assert demo["errors"] == [] and demo["words"] > 50 and demo["content_type"] == "paraphrased_summary"
    assert len(demo["sha256"]) == 16
    assert gone["errors"] == ["file not collected"] and gone["sha256"] is None and gone["words"] == 0


def test_main_writes_the_manifest_with_the_snapshot_id(env, monkeypatch):
    _write_sources(env / "sources.csv", [_row("demo")])
    monkeypatch.setattr(collect, "SOURCES_CSV", env / "sources.csv")
    collect.main()
    m = json.loads((env / "artifacts" / "raw" / "manifest.json").read_text())
    assert m["files"] == 1 and m["sources"] == 1 and m["invalid"] == 0
    assert m["snapshot_id"] == collect.snapshot_id(env / "artifacts" / "raw" / "kb")
    assert m["gcs_snapshot"] is None                            # STORAGE_BACKEND=local uploads nothing
    assert (env / "artifacts" / "logs" / "data-collector.log").exists()


def test_main_fails_on_an_invalid_source_and_does_not_upload(env, monkeypatch):
    _write_sources(env / "sources.csv", [_row("demo"), _row("gone")])
    monkeypatch.setattr(collect, "SOURCES_CSV", env / "sources.csv")
    monkeypatch.setattr(collect, "upload", lambda *a: pytest.fail("must not upload an invalid snapshot"))
    with pytest.raises(SystemExit, match="1 source file"):
        collect.main()
    m = json.loads((env / "artifacts" / "raw" / "manifest.json").read_text())
    assert m["invalid"] == 1 and m["gcs_snapshot"] is None


class FakeBlob:
    def __init__(self, bucket, name):
        self.bucket, self.name = bucket, name

    def upload_from_filename(self, path, content_type=None, if_generation_match=None):
        if if_generation_match == 0 and self.name in self.bucket.existing:
            raise self.bucket.error
        self.bucket.uploaded.append(self.name)


class FakeBucket:
    def __init__(self, existing=(), error=Exception("412 Precondition Failed")):
        self.existing, self.error, self.uploaded = set(existing), error, []

    def blob(self, name):
        return FakeBlob(self, name)


def _fake_storage(monkeypatch, bucket):
    storage = types.SimpleNamespace(Client=lambda: types.SimpleNamespace(bucket=lambda name: bucket))
    cloud = types.ModuleType("google.cloud")
    cloud.storage = storage
    monkeypatch.setitem(sys.modules, "google.cloud", cloud)
    monkeypatch.setitem(sys.modules, "google.cloud.storage", storage)


def test_upload_writes_the_live_copy_and_a_frozen_snapshot(env, monkeypatch):
    out = env / "raw"
    out.mkdir()
    (out / "a.md").write_text("x")
    bucket = FakeBucket(existing={"snapshots/kb-1/a.md"})      # the frozen copy exists already: kept, not an error
    _fake_storage(monkeypatch, bucket)
    monkeypatch.setattr(collect, "STORAGE_BACKEND", "gcs")
    monkeypatch.setattr(collect, "GCS_BUCKET", "bkt")
    assert collect.upload(out, "kb-1", collect.logger()) == "gs://bkt/snapshots/kb-1/"
    assert bucket.uploaded == ["kb/docs/a.md"]


def test_upload_reraises_errors_other_than_already_exists(env, monkeypatch):
    out = env / "raw"
    out.mkdir()
    (out / "a.md").write_text("x")
    _fake_storage(monkeypatch, FakeBucket(existing={"snapshots/kb-1/a.md"}, error=RuntimeError("403 Forbidden")))
    monkeypatch.setattr(collect, "STORAGE_BACKEND", "gcs")
    with pytest.raises(RuntimeError, match="403"):
        collect.upload(out, "kb-1", collect.logger())


def test_full_text_mode_uses_the_fetcher(env, monkeypatch):
    seen = []
    monkeypatch.setattr(collect, "MODE", "full_text")
    monkeypatch.setattr(fetch_full_text, "fetch", lambda rows, out: seen.append([r["doc_id"] for r in rows]))
    files = collect.collect([_row("demo")], env / "raw")
    assert seen == [["demo"]] and files[0]["errors"] == ["file not collected"]


def test_fetcher_writes_front_matter_and_skips_failed_pages(tmp_path, monkeypatch, capsys):
    pages = {"https://example.org/ok": "<html>ok</html>"}
    monkeypatch.setattr(fetch_full_text.trafilatura, "fetch_url", lambda url: pages.get(url))
    monkeypatch.setattr(fetch_full_text.trafilatura, "extract", lambda html, **kw: "# Heading\nSome text here.")
    fetch_full_text.fetch([_row("ok"), _row("down")], tmp_path)
    text = (tmp_path / "ok.md").read_text()
    assert text.startswith("---\ndoc_id: ok\n") and "content_type: full_text" in text
    assert "## Heading" in text                                 # page titles become section headings
    assert not (tmp_path / "down.md").exists()
    assert "FAILED down" in capsys.readouterr().out
