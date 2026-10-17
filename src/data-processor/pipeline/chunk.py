"""Pipeline step 1 - kb-preprocess: KB Markdown files -> cleaned, section-aware chunks.

in : $KB_DIR/*.md                       (data-collector output artifacts/raw/kb; 23 files)
out: $ARTIFACTS_DIR/kb/chunks.jsonl     one chunk per line {id, document, metadata}
     $ARTIFACTS_DIR/kb/manifest.json    kb snapshot id, chunker params, counts per doc
"""
import json
from collections import Counter

import kb
from pipeline.common import ARTIFACTS, KB_DIR, logger, now, write_json


def main():
    log = logger("kb-preprocess")
    snap = kb.snapshot_id(KB_DIR)
    log.info("input %s  snapshot=%s files=%d bytes=%d", KB_DIR, snap["snapshot_id"], snap["files"], snap["bytes"])
    collected = ARTIFACTS / "raw" / "manifest.json"          # written by the data-collector container
    if collected.exists():
        want = json.loads(collected.read_text())["snapshot_id"]
        if want != snap["snapshot_id"]:
            raise SystemExit(f"input snapshot {snap['snapshot_id']} != data-collector snapshot {want}")
        log.info("input matches data-collector snapshot %s", want)
    chunks = kb.load_all(KB_DIR)
    for c in chunks:
        c["metadata"]["kb_snapshot"] = snap["snapshot_id"]
    out = ARTIFACTS / "kb" / "chunks.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    per_doc = Counter(c["metadata"]["doc_id"] for c in chunks)
    lens = sorted(len(c["document"]) for c in chunks)
    manifest = {
        "step": "kb-preprocess", "created_at": now(), **snap,
        "chunker": {"split": "## headings, then sentences", "max_chars": kb.MAX_CHARS, "overlap_chars": kb.OVERLAP,
                    "overlap": "trailing whole sentences, at most overlap_chars",
                    "dedupe": "sha1 of passage"},
        "chunks": len(chunks), "docs": len(per_doc),
        "chunk_chars": {"min": lens[0], "median": lens[len(lens) // 2], "max": lens[-1]},
        "chunks_per_doc": dict(sorted(per_doc.items())),
    }
    write_json(ARTIFACTS / "kb" / "manifest.json", manifest)
    log.info("wrote %d chunks from %d docs -> %s (median %d chars)", len(chunks), len(per_doc), out,
             manifest["chunk_chars"]["median"])


if __name__ == "__main__":
    main()
