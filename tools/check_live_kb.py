"""Check that a live ChromaDB collection matches the knowledge base in knowledge_base/docs.

    python tools/check_live_kb.py                          # Cloud Run bp-chromadb (needs gcloud login + run.invoker)
    python tools/check_live_kb.py --url http://localhost:8000   # local docker-compose chromadb

The expected chunks are rebuilt from knowledge_base/docs with the same chunker the pipeline uses
(src/data-processor/kb.py), so the check does not depend on stale artifacts. Compared:
  1. collection metadata kb_snapshot == snapshot id of knowledge_base/docs
  2. count == number of chunks
  3. same chunk ids, and for each id the same document text and metadata
Only stdlib + requests + pyyaml are needed (talks to Chroma's REST API directly, no chromadb client).
Exit code 0 = consistent, 1 = mismatch, 2 = could not reach / read the collection.
"""
import argparse
import subprocess
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "data-processor"))
import kb  # noqa: E402  (the pipeline's own chunker + snapshot id)

V2 = "/api/v2/tenants/default_tenant/databases/default_database"


def gcloud(*args: str) -> str:
    return subprocess.run(["gcloud", *args], check=True, capture_output=True, text=True).stdout.strip()


class Chroma:
    def __init__(self, url: str, token: str | None):
        self.url = url.rstrip("/")
        self.s = requests.Session()
        if token:
            self.s.headers["Authorization"] = f"Bearer {token}"
        # Chroma 0.6 serves both v1 and v2; prefer v2, fall back to v1
        self.prefix = V2 if self.s.get(f"{self.url}/api/v2/heartbeat", timeout=30).ok else "/api/v1"
        self.s.get(f"{self.url}{self.prefix.split('/tenants')[0]}/heartbeat", timeout=30).raise_for_status()

    def _req(self, method: str, path: str, **kw):
        r = self.s.request(method, f"{self.url}{self.prefix}{path}", timeout=120, **kw)
        if not r.ok:
            raise RuntimeError(f"{method} {path} -> HTTP {r.status_code}: {r.text[:300]}")
        return r.json()

    def collection(self, name: str) -> dict:
        return self._req("GET", f"/collections/{name}")

    def count(self, cid: str) -> int:
        return self._req("GET", f"/collections/{cid}/count")

    def get_all(self, cid: str, page: int = 100) -> dict:
        out = {}
        offset = 0
        while True:
            r = self._req("POST", f"/collections/{cid}/get",
                          json={"limit": page, "offset": offset, "include": ["documents", "metadatas"]})
            for i, doc, md in zip(r["ids"], r["documents"], r["metadatas"]):
                out[i] = {"document": doc, "metadata": md or {}}
            if len(r["ids"]) < page:
                return out
            offset += page


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", help="ChromaDB URL (default: Cloud Run URL of --service)")
    ap.add_argument("--project", default="ac215-project-509923")
    ap.add_argument("--region", default="us-central1")
    ap.add_argument("--service", default="bp-chromadb")
    ap.add_argument("--collection", default="care_kb")
    ap.add_argument("--kb-dir", default=str(ROOT / "knowledge_base" / "docs"))
    ap.add_argument("--show", type=int, default=10, help="max mismatching ids to print per category")
    a = ap.parse_args()

    # expected state, straight from the repo
    snap = kb.snapshot_id(a.kb_dir)
    expected = {c["id"]: c for c in kb.load_all(a.kb_dir)}
    for c in expected.values():
        c["metadata"]["kb_snapshot"] = snap["snapshot_id"]   # stamped by kb-preprocess
    print(f"local  : {a.kb_dir}  snapshot={snap['snapshot_id']}  files={snap['files']}  chunks={len(expected)}")

    # live state
    try:
        url, token = a.url, None
        if not url:
            url = gcloud("run", "services", "describe", a.service, f"--project={a.project}",
                         f"--region={a.region}", "--format=value(status.url)")
        if url.startswith("https://"):
            token = gcloud("auth", "print-identity-token")
        db = Chroma(url, token)
        coll = db.collection(a.collection)
        live_count = db.count(coll["id"])
        live = db.get_all(coll["id"])
    except (subprocess.CalledProcessError, RuntimeError, requests.RequestException) as e:
        err = e.stderr.strip() if isinstance(e, subprocess.CalledProcessError) else e
        print(f"ERROR reading live collection: {err}")
        sys.exit(2)
    md = coll.get("metadata") or {}
    print(f"live   : {url}  api={db.prefix.split('/tenants')[0]}  collection={a.collection}  "
          f"kb_snapshot={md.get('kb_snapshot')}  count={live_count}")
    print(f"         embed_model={md.get('embed_model')}  chunker={md.get('chunker')}  space={md.get('hnsw:space')}")

    problems = []
    if md.get("kb_snapshot") != snap["snapshot_id"]:
        problems.append(f"kb_snapshot: live {md.get('kb_snapshot')} != local {snap['snapshot_id']}")
    if live_count != len(expected):
        problems.append(f"count: live {live_count} != local {len(expected)}")
    missing = sorted(expected.keys() - live.keys())
    extra = sorted(live.keys() - expected.keys())
    text_diff = sorted(i for i in expected.keys() & live.keys() if expected[i]["document"] != live[i]["document"])
    md_diff = sorted(i for i in expected.keys() & live.keys() if expected[i]["metadata"] != live[i]["metadata"])
    for label, ids in [("missing in live", missing), ("extra in live", extra),
                       ("document text differs", text_diff), ("metadata differs", md_diff)]:
        if ids:
            problems.append(f"{label}: {len(ids)}  e.g. {', '.join(ids[:a.show])}")
    if md_diff:
        i = md_diff[0]
        e, l = expected[i]["metadata"], live[i]["metadata"]
        keys = sorted(k for k in e.keys() | l.keys() if e.get(k) != l.get(k))
        problems.append(f"  first metadata diff ({i}): " + "; ".join(f"{k}: live={l.get(k)!r} local={e.get(k)!r}" for k in keys))

    if problems:
        print("\nINCONSISTENT")
        for p in problems:
            print("  - " + p)
        sys.exit(1)
    print(f"\nCONSISTENT: {len(expected)} chunks, ids, texts and metadata all match snapshot {snap['snapshot_id']}")


if __name__ == "__main__":
    main()
