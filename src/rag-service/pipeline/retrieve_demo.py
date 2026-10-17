"""Pipeline step 3 - retrieval-demo: end-to-end retrieval evidence (query -> hybrid retrieval + rerank -> context).

in : example questions (EXAMPLE_QUERIES, or argv)
out: $ARTIFACTS_DIR/retrieval/retrieval_examples.json   full ranked hits with metadata + scores
     $ARTIFACTS_DIR/retrieval/retrieval_examples.md     human-readable version for the milestone report
"""
import sys

import retrieval
import vectordb
from pipeline.common import ARTIFACTS, logger, now, write_json

EXAMPLE_QUERIES = [
    "How can I get my cat with kidney disease to drink more water?",
    "What are the signs that chronic kidney disease is getting worse in a cat?",
    "How do I give subcutaneous fluids to my cat at home?",
]
K = 3


def main():
    log = logger("retrieval-demo")
    queries = sys.argv[1:] or EXAMPLE_QUERIES
    coll = vectordb.collection()
    meta = coll.metadata or {}
    log.info("collection=%s count=%d kb_snapshot=%s embed_model=%s", vectordb.COLLECTION, coll.count(),
             meta.get("kb_snapshot"), meta.get("embed_model"))
    rr = retrieval.RERANK_MODEL_NAME if retrieval.reranker() else "off"
    results, md = [], [f"# Retrieval examples\n\nGenerated {now()} - collection `{vectordb.COLLECTION}` "
                       f"({coll.count()} chunks), KB snapshot `{meta.get('kb_snapshot')}`, "
                       f"embeddings: {meta.get('embed_model')}. Pipeline: dense top-{retrieval.CANDIDATES} + "
                       f"BM25 top-{retrieval.CANDIDATES} -> RRF (k={retrieval.RRF_K}) -> reranker: {rr}; top-{K} shown.\n"
                       "Columns: `cos` = cosine similarity (the answer step needs >= 0.35), `vec`/`bm25` = rank in each "
                       "retriever (- = not in its top 20), `rerank` = cross-encoder score.\n"]
    for q in queries:
        hits = retrieval.search(q, where={"species": "cat"}, mode="rerank", k=K)
        results.append({"query": q, "k": K, "hits": [{
            "rank": i + 1, "score": h["score"], "vector_rank": h.get("vector_rank"), "bm25_rank": h.get("bm25_rank"),
            "rrf": h.get("rrf"), "rerank": h.get("rerank"), "chunk_id": h["id"], "title": h["title"], "publisher": h["publisher"],
            "section": h["section"], "source_url": h["source_url"], "text": h["text"]} for i, h in enumerate(hits)]})
        log.info("query=%r -> %s", q, [(h["id"], h["score"], h.get("rerank")) for h in hits])
        md.append(f"\n## Query\n> {q}\n\n### Retrieved context\n")
        for i, h in enumerate(hits):
            snippet = h["text"].replace("\n", " ")
            md.append(f"{i + 1}. **{h['title']}** - {h['publisher']} - section *{h['section']}*  \n"
                      f"   cos {h['score']} · vec {h.get('vector_rank') or '-'} · bm25 {h.get('bm25_rank') or '-'} · "
                      f"rerank {h.get('rerank', '-')}  \n"
                      f"   `{h['id']}` - {h['source_url']}  \n   > {snippet[:400]}{'...' if len(snippet) > 400 else ''}\n")
    write_json(ARTIFACTS / "retrieval" / "retrieval_examples.json",
               {"created_at": now(), "collection": vectordb.COLLECTION, "collection_metadata": meta, "results": results})
    (ARTIFACTS / "retrieval" / "retrieval_examples.md").write_text("\n".join(md))
    log.info("wrote %d retrieval examples -> %s", len(results), ARTIFACTS / "retrieval")


if __name__ == "__main__":
    main()
