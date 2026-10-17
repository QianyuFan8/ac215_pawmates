"""Source validation + snapshot ids:  cd src/data-collector && uv run pytest"""
import csv
from pathlib import Path

import collect

REPO = Path(__file__).resolve().parents[3]
GOOD = """---
doc_id: demo
title: Demo
publisher: Test
source_url: https://example.org/demo
topic: hydration
species: cat
content_type: paraphrased_summary
---
# Demo
## Section
""" + "word " * 60
ROW = {"doc_id": "demo", "source_url": "https://example.org/demo", "file": "docs/demo.md", "publisher": "Test"}


def test_valid_file_passes():
    assert collect.validate(ROW, GOOD) == []


def test_mismatch_and_missing_fields_are_reported():
    errs = collect.validate({**ROW, "source_url": "https://other.org"}, GOOD.replace("topic: hydration\n", ""))
    assert any("source_url" in e for e in errs) and any("'topic'" in e for e in errs)
    assert any("headings" in e for e in collect.validate(ROW, GOOD.replace("## Section", "Section")))


def test_every_real_source_is_valid():
    rows = list(csv.DictReader(open(REPO / "knowledge_base" / "sources.csv")))
    for r in rows:
        text = (REPO / "knowledge_base" / r["file"]).read_text(encoding="utf-8")
        assert collect.validate(r, text) == [], r["doc_id"]


def test_snapshot_matches_data_versions():
    import json
    want = json.loads((REPO / "data" / "VERSIONS.json").read_text())["datasets"]["care_kb"]["snapshot_id"]
    assert collect.snapshot_id(REPO / "knowledge_base" / "docs") == want
