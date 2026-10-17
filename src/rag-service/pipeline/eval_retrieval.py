"""Pipeline step - retrieval-eval: compare retrieval modes on a labelled question set.

in : $KB_EVAL (knowledge_base/eval/retrieval_gold.jsonl: question + relevant doc_ids, labelled by the team)
     ChromaDB collection filled by kb-embed-load
out: $ARTIFACTS_DIR/retrieval/eval.json   per-question ranks for every mode + summary
     $ARTIFACTS_DIR/retrieval/eval.md     table for the milestone report

Relevance is judged per DOCUMENT: a retrieved chunk counts if its doc_id is in relevant_docs.
Metrics (k = 4 = passages the answer step may use):
  Hit@1      top chunk comes from a relevant doc
  Hit@4      at least one of the top 4 chunks does
  Recall@4   share of the relevant docs that appear in the top 4
  MRR@20     mean of 1 / rank of the first relevant chunk (0 if none in the top 20)
"""
import json
import os
import time
from pathlib import Path

import hashlib

import retrieval
import vectordb
from pipeline.common import ARTIFACTS, logger, now, write_json

GOLD = Path(os.getenv("KB_EVAL", "/srv/kb/eval/retrieval_gold.jsonl"))
K = 4
DEPTH = 20


def eval_snapshot() -> str:
    """Same content-addressed id as tools/data_version.py (dataset rag_eval)."""
    h = hashlib.sha256()
    for p in sorted(GOLD.parent.glob("*.jsonl")):
        h.update(p.name.encode())
        h.update(hashlib.sha256(p.read_bytes()).digest())
    return f"eval-{h.hexdigest()[:12]}"


def metrics(ranked_docs: list[str], relevant: set[str]) -> dict:
    first = next((i + 1 for i, d in enumerate(ranked_docs[:DEPTH]) if d in relevant), None)
    return {"hit1": float(bool(ranked_docs) and ranked_docs[0] in relevant),
            "hit4": float(any(d in relevant for d in ranked_docs[:K])),
            "recall4": len(relevant & set(ranked_docs[:K])) / len(relevant),
            "mrr": 1.0 / first if first else 0.0, "first_relevant_rank": first}


def summarize(rows: list[dict]) -> dict:
    keys = ("hit1", "hit4", "recall4", "mrr")
    return {k: round(sum(r[k] for r in rows) / len(rows), 3) for k in keys} | {"n": len(rows)}


def main():
    log = logger("retrieval-eval")
    gold = [json.loads(line) for line in GOLD.read_text().splitlines() if line.strip()]
    coll = vectordb.collection()
    meta = coll.metadata or {}
    modes = list(retrieval.MODES) if retrieval.reranker() else [m for m in retrieval.MODES if m != "rerank"]
    log.info("questions=%d eval_snapshot=%s kb_snapshot=%s modes=%s", len(gold),
             eval_snapshot(), meta.get("kb_snapshot"), modes)

    per_q, summary, latency = [], {}, {}
    for mode in modes:
        rows, t0 = [], time.time()
        for g in gold:
            hits = retrieval.search(g["question"], where={"species": "cat"}, mode=mode, k=DEPTH)
            m = metrics([h["doc_id"] for h in hits], set(g["relevant_docs"]))
            rows.append({**m, "qid": g["qid"], "type": g["type"], "mode": mode, "top4": [h["id"] for h in hits[:K]]})
        latency[mode] = round((time.time() - t0) * 1000 / len(gold), 1)
        summary[mode] = {"all": summarize(rows),
                         **{t: summarize([r for r in rows if r["type"] == t]) for t in ("paraphrase", "keyword")},
                         "ms_per_query": latency[mode]}
        per_q.extend(rows)
        log.info("%-7s %s  (%.0f ms/query)", mode, summary[mode]["all"], latency[mode])

    write_json(ARTIFACTS / "retrieval" / "eval.json", {
        "created_at": now(), "kb_snapshot": meta.get("kb_snapshot"), "embed_model": meta.get("embed_model"),
        "reranker": retrieval.RERANK_MODEL_NAME if retrieval.reranker() else None,
        "candidates": retrieval.CANDIDATES, "rrf_k": retrieval.RRF_K, "k": K, "summary": summary, "per_question": per_q})

    md = [f"# Retrieval evaluation\n\nGenerated {now()} - {len(gold)} labelled questions "
          f"(`knowledge_base/eval/retrieval_gold.jsonl`), KB snapshot `{meta.get('kb_snapshot')}`, "
          f"{coll.count()} chunks. Candidates per retriever: {retrieval.CANDIDATES}, RRF k={retrieval.RRF_K}.\n",
          "| Mode | Hit@1 | Hit@4 | Recall@4 | MRR@20 | Hit@1 paraphrase | Hit@1 keyword | ms/query |",
          "|---|---|---|---|---|---|---|---|"]
    for mode in modes:
        s = summary[mode]
        md.append(f"| {mode} | {s['all']['hit1']} | {s['all']['hit4']} | {s['all']['recall4']} | {s['all']['mrr']} | "
                  f"{s['paraphrase']['hit1']} | {s['keyword']['hit1']} | {s['ms_per_query']} |")
    md.append("\n## First relevant rank per question\n")
    md.append("| qid | type | question | " + " | ".join(modes) + " |")
    md.append("|---|---|---|" + "---|" * len(modes))
    for g in gold:
        ranks = [next(r["first_relevant_rank"] for r in per_q if r["qid"] == g["qid"] and r["mode"] == m) for m in modes]
        md.append(f"| {g['qid']} | {g['type']} | {g['question']} | " + " | ".join(str(r or "-") for r in ranks) + " |")
    (ARTIFACTS / "retrieval" / "eval.md").write_text("\n".join(md) + "\n")
    log.info("wrote %s", ARTIFACTS / "retrieval" / "eval.md")


if __name__ == "__main__":
    main()
