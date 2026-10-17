"""Chunking + dataset snapshot ids (kb.py). Runs without ChromaDB:  cd src/rag-service && uv run pytest"""
from pathlib import Path

import kb

KB_DOCS = Path(__file__).resolve().parents[3] / "knowledge_base" / "docs"

DOC = """---
doc_id: demo
title: Demo page
publisher: Test
---
# Demo page
> paraphrased summary
Intro text about cats.
## Water
""" + " ".join(f"Cats like fresh water, tip number {i}." for i in range(80)) + """
## Food
Feed small meals.
"""

def test_chunks_split_on_headings_and_respect_max_chars(tmp_path):
    meta, body = kb.load_doc(_write(tmp_path, "demo.md", DOC))
    chunks = kb.chunk(meta, body)
    sections = [c["metadata"]["section"] for c in chunks]
    assert sections[0] == "Overview" and "Water" in sections and sections[-1] == "Food"
    assert sum(s == "Water" for s in sections) > 1           # long section was split
    assert [c["id"] for c in chunks] == [f"demo::{i:03d}" for i in range(len(chunks))]
    for c in chunks:
        assert c["document"].startswith("Demo page - ")
        assert len(c["document"].split("\n", 1)[1]) <= kb.MAX_CHARS + kb.OVERLAP + 30
        assert "paraphrased summary" not in c["document"]
        assert c["document"].endswith(".")                       # chunks end on a sentence boundary

def test_overlap_is_whole_sentences(tmp_path):
    meta, body = kb.load_doc(_write(tmp_path, "demo.md", DOC))
    water = [c["document"].split("\n", 1)[1] for c in kb.chunk(meta, body) if c["metadata"]["section"] == "Water"]
    for prev, nxt in zip(water, water[1:]):
        first = nxt.split(". ")[0] + "."
        overlap = prev[prev.index(first):]                           # tail of prev, starting at a sentence boundary
        assert nxt.startswith(overlap) and 0 < len(overlap) <= kb.OVERLAP

def test_load_all_drops_duplicate_passages(tmp_path):
    _write(tmp_path, "a.md", DOC)
    _write(tmp_path, "b.md", DOC.replace("doc_id: demo", "doc_id: copy"))
    both = kb.load_all(str(tmp_path))
    single = kb.chunk(*kb.load_doc(tmp_path / "a.md"))
    assert len(both) == len(single)

def test_real_knowledge_base_chunks():
    chunks = kb.load_all(str(KB_DOCS))
    assert len(chunks) > 100
    assert all(c["metadata"]["source_url"] for c in chunks)

def test_snapshot_id_is_stable_and_ignores_hidden_files(tmp_path):
    _write(tmp_path, "a.md", DOC)
    first = kb.snapshot_id(str(tmp_path))
    _write(tmp_path, ".DS_Store", "junk")
    assert kb.snapshot_id(str(tmp_path)) == first
    _write(tmp_path, "a.md", DOC + "edit")
    assert kb.snapshot_id(str(tmp_path))["snapshot_id"] != first["snapshot_id"]

def _write(folder: Path, name: str, text: str) -> Path:
    p = folder / name
    p.write_text(text, encoding="utf-8")
    return p
