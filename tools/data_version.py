"""Dataset versioning: content-addressed snapshot IDs for every dataset + which container consumes it.

    python tools/data_version.py            # recompute -> data/VERSIONS.json (commit it with the data change)
    python tools/data_version.py --check    # CI: fail if data changed but VERSIONS.json was not updated

Snapshot id = sha256 over (relative path, file sha256) of every file in the dataset folder, so the same
files give the same id on every machine. The pipeline containers recompute the id at run time and log it,
and write it into their outputs (artifacts/kb/manifest.json, ChromaDB collection metadata,
artifacts/case/case_ingest.json), so every output can be traced back to the exact data version.
data-collector (STORAGE_BACKEND=gcs) additionally freezes the KB in gs://$GCS_BUCKET/snapshots/<id>/.
"""
import argparse
import hashlib
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DATASETS = {
    # name: (folder, glob, id prefix, consumers)
    "care_kb": ("knowledge_base/docs", "*.md", "kb",
                ["data-collector (validates, uploads to gs://.../snapshots/<id>/)",
                 "data-processor: kb-preprocess -> kb-embed-load (stamps kb_snapshot into ChromaDB)",
                 "rag-service: rag, retrieval-demo, retrieval-eval (read the collection)"]),
    "rag_eval": ("knowledge_base/eval", "*.jsonl", "eval",
                 ["rag-service: retrieval-eval (retrieval_gold.jsonl)",
                  "rag-service: scope-eval (scope_gold.jsonl)"]),
}
# every observation case is its own dataset (one folder per case under data/observations)
for _case in sorted(ROOT.glob("data/observations/*/pet_profile.json")):
    DATASETS[_case.parent.name] = (str(_case.parent.relative_to(ROOT)), "*", "case",
                                   ["api-service: case-ingest (SEED_CASE)", "tools/evaluate_case.py", "tools/validate_case.py"]
                                   + (["tools/asr_wer_eval.py"] if (_case.parent / "audio").exists() else []))


def snapshot(folder: Path, pattern: str, prefix: str) -> dict:
    # skip hidden files (.DS_Store etc.) so OS clutter never changes the snapshot id
    files = sorted(p for p in folder.rglob(pattern)
                   if p.is_file() and not any(part.startswith(".") for part in p.relative_to(folder).parts))
    h, total, listing = hashlib.sha256(), 0, []
    for p in files:
        data = p.read_bytes()
        fh = hashlib.sha256(data).hexdigest()
        h.update(str(p.relative_to(folder)).encode()); h.update(bytes.fromhex(fh))
        total += len(data)
        listing.append({"path": str(p.relative_to(folder)), "sha256": fh[:16], "bytes": len(data)})
    return {"snapshot_id": f"{prefix}-{h.hexdigest()[:12]}", "files": len(files), "bytes": total, "listing": listing}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    out = ROOT / "data" / "VERSIONS.json"
    current = {}
    for name, (folder, pattern, prefix, consumers) in DATASETS.items():
        s = snapshot(ROOT / folder, pattern, prefix)
        current[name] = {"path": folder, "snapshot_id": s["snapshot_id"], "files": s["files"], "bytes": s["bytes"],
                         "consumed_by": consumers, "files_detail": s["listing"]}
    if args.check:
        old = json.loads(out.read_text()) if out.exists() else {}
        bad = [n for n in current if old.get("datasets", {}).get(n, {}).get("snapshot_id") != current[n]["snapshot_id"]]
        if bad:
            sys.exit(f"data changed but data/VERSIONS.json is stale for: {bad}. Run: python tools/data_version.py")
        print("data versions up to date:", {n: current[n]["snapshot_id"] for n in current})
        return
    out.write_text(json.dumps({"generated": date.today().isoformat(), "algorithm": "sha256(relpath + sha256(file)), 12 hex",
                               "datasets": current}, indent=2))
    for n, d in current.items():
        print(f"{n:12} {d['snapshot_id']}  {d['files']} files  {d['bytes'] / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
