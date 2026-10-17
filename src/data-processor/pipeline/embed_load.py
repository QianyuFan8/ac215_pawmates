"""Pipeline step 2 - kb-embed-load: chunks.jsonl -> embeddings -> ChromaDB collection `care_kb`.

in : $ARTIFACTS_DIR/kb/chunks.jsonl + manifest.json   (from kb-preprocess)
out: chromadb collection (reset each run, so the DB always equals exactly one KB snapshot)
     $ARTIFACTS_DIR/kb/vectordb.json                  collection name, count, embedding model, kb snapshot
"""
import json
import time

import vectordb
from pipeline.common import ARTIFACTS, logger, now, write_json


def main():
    log = logger("kb-embed-load")
    manifest = json.loads((ARTIFACTS / "kb" / "manifest.json").read_text())
    chunks = [json.loads(l) for l in open(ARTIFACTS / "kb" / "chunks.jsonl")]
    log.info("loaded %d chunks, kb snapshot=%s", len(chunks), manifest["snapshot_id"])
    t0 = time.time()
    coll = vectordb.collection(reset=True, metadata={
        "kb_snapshot": manifest["snapshot_id"], "embed_model": vectordb.EMBED_MODEL_NAME,
        "chunker": f"{manifest['chunker']['max_chars']}/{manifest['chunker']['overlap_chars']}"})
    count = vectordb.upsert_chunks(coll, chunks)
    secs = round(time.time() - t0, 1)
    info = {"step": "kb-embed-load", "created_at": now(), "chroma_url": vectordb.CHROMA_URL,
            "collection": vectordb.COLLECTION, "count": count, "embed_model": vectordb.EMBED_MODEL_NAME,
            "distance": "cosine", "kb_snapshot": manifest["snapshot_id"], "seconds": secs}
    write_json(ARTIFACTS / "kb" / "vectordb.json", info)
    log.info("embedded + upserted %d vectors into '%s' in %.1fs (model: %s)", count, vectordb.COLLECTION, secs,
             vectordb.EMBED_MODEL_NAME)
    if count != len(chunks):
        raise SystemExit(f"count mismatch: {count} in DB vs {len(chunks)} chunks")


if __name__ == "__main__":
    main()
