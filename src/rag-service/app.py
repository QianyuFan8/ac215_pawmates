"""RAG container (proposal Path 2): scope check -> hybrid retrieve + rerank -> evidence check -> grounded answer.

The collection holds ONLY curated public care passages - never pet records or group messages.
"""
import os
import re
import time

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

import retrieval
import vectordb

RAG_MODE = os.getenv("RAG_MODE", "rerank")                          # vector | bm25 | hybrid | rerank
MIN_SCORE = float(os.getenv("RAG_MIN_SCORE", "0.35"))
LLM_KEY = "" if os.getenv("LLM_API_KEY", "") in ("", "none") else os.getenv("LLM_API_KEY")

app = FastAPI(title="BetterPaws RAG")


def ensure_ready():
    """The collection is filled by the data-processor container (kb-preprocess -> kb-embed-load). This service only
    reads it, and refuses to answer if it is empty or was embedded with a different model than queries use."""
    c = vectordb.collection()
    if c.count() == 0:
        raise HTTPException(503, "knowledge base is empty: run the data-processor jobs (kb-preprocess, kb-embed-load)")
    built_with = (c.metadata or {}).get("embed_model")
    if built_with and built_with != vectordb.EMBED_MODEL_NAME:
        raise HTTPException(503, f"collection embedded with '{built_with}' but queries use '{vectordb.EMBED_MODEL_NAME}'")


@app.get("/health")
def health():
    return {"ok": True, "collection": vectordb.COLLECTION}


@app.get("/stats")
def stats():
    c = vectordb.collection()
    return {"collection": vectordb.COLLECTION, "count": c.count(), "metadata": c.metadata,
            "retrieval": {"mode": RAG_MODE, "candidates": retrieval.CANDIDATES, "rrf_k": retrieval.RRF_K,
                          "reranker": retrieval.RERANK_MODEL_NAME if retrieval.reranker() else None,
                          "min_score": MIN_SCORE}}


# ---------------- scope check (rules) ----------------
OUT_OF_SCOPE = [
    (r"\b(how (much|many) (mg|milligram|ml|pill)|dose|dosage|mg/kg)\b", "dosing"),
    (r"\b(does|do) (my|she|he|mimi)\b.*\b(have|got)\b|\bdiagnos", "diagnosis"),
    (r"\bshould i (stop|start|change) (her|his|the)? ?(med|medication|pill|fluids)", "treatment_change"),
]
EMERGENCY = r"\b(not breathing|seizure|collapsed|can't stand|hasn't peed|no urine|blood in (vomit|urine)|ate (a )?lil(y|ies)|poison)"


def scope(question: str):
    ql = question.lower()
    if re.search(EMERGENCY, ql):
        return "emergency"
    for pat, kind in OUT_OF_SCOPE:
        if re.search(pat, ql):
            return kind
    return None


class AskIn(BaseModel):
    question: str
    species: str = "cat"
    topic: str | None = None


SYS = """You answer general cat-care questions for a pet owner using ONLY the numbered passages.
Cite passages inline like [1] or [2][3] after each claim. If the passages do not answer the question, say so plainly.
Do not diagnose, do not give drug doses, and suggest asking the veterinarian for anything specific to the pet. Max 150 words."""


def retrieve(question: str, species: str, topic: str | None):
    where = {"species": species} if not topic else {"$and": [{"species": species}, {"topic": topic}]}
    return retrieval.search(question, where=where, mode=RAG_MODE)


@app.post("/answer")
def answer(body: AskIn):
    t0 = time.time()
    s = scope(body.question)
    if s == "emergency":
        return {"answer": "This may be an emergency. Please contact your veterinarian or an emergency animal hospital now.",
                "citations": [], "sufficient": False, "scope": s}
    ensure_ready()
    hits = retrieve(body.question, body.species, body.topic)
    # hits are ordered by the reranker; the sufficiency gate stays on cosine similarity (comparable across modes)
    good = [h for h in hits if h["score"] >= MIN_SCORE][:4]   # selective context: fewer, better passages
    refusal = {"dosing": "I can't give medication doses", "diagnosis": "I can't diagnose your pet",
               "treatment_change": "I can't advise on changing treatment"}.get(s)
    if not good:
        return {"answer": (refusal + " - please ask your veterinarian. " if refusal else "")
                          + "The BetterPaws knowledge base doesn't have enough information to answer that. "
                          "Please ask your veterinarian.", "citations": [], "sufficient": False, "scope": s,
                "retrieved": hits[:5], "latency_ms": int((time.time() - t0) * 1000)}
    ctx = "\n\n".join(f"[{i + 1}] ({h['title']}, {h['publisher']})\n{h['text']}" for i, h in enumerate(good))
    prefix = (refusal + " - please ask your veterinarian. Here is general information that may help: ") if refusal else ""
    if LLM_KEY:
        from openai import OpenAI
        cli = OpenAI(base_url=os.getenv("LLM_BASE_URL"), api_key=LLM_KEY)
        r = cli.chat.completions.create(model=os.getenv("LLM_MODEL", "gpt-4o-mini"), temperature=0.1,
                                        messages=[{"role": "system", "content": SYS},
                                                  {"role": "user", "content": f"QUESTION: {body.question}\n\nPASSAGES:\n{ctx}"}])
        text = r.choices[0].message.content
    else:  # extractive fallback: best 2 sentences per top passage, cited
        parts = []
        for i, h in enumerate(good[:3]):
            body_txt = h["text"].split("\n", 1)[-1]
            sents = re.split(r"(?<=[.!?])\s+", body_txt)
            qw = set(re.findall(r"[a-z]{4,}", body.question.lower()))
            sents.sort(key=lambda x: -len(qw & set(re.findall(r"[a-z]{4,}", x.lower()))))
            parts.append(" ".join(sents[:2]) + f" [{i + 1}]")
        text = " ".join(parts)
    cites = [{"n": i + 1, "title": h["title"], "publisher": h["publisher"], "url": h["source_url"],
              "section": h["section"], "score": h["score"], "rerank": h.get("rerank"), "chunk_id": h["id"]}
             for i, h in enumerate(good)]
    return {"answer": prefix + text, "citations": cites, "sufficient": True, "scope": s,
            "latency_ms": int((time.time() - t0) * 1000)}
