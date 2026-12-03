"""RAG container (proposal Path 2): scope check -> hybrid retrieve + rerank -> evidence check -> grounded answer.

The collection holds ONLY curated public care passages - never pet records or group messages.
"""
import logging
import os
import re
import threading
import time

from chromadb.errors import InvalidCollectionException, NotFoundError
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

import obs
import retrieval
import scope_classifier
import vectordb

RAG_MODE = os.getenv("RAG_MODE", "rerank")                          # vector | bm25 | hybrid | rerank
MIN_SCORE = float(os.getenv("RAG_MIN_SCORE", "0.35"))
LLM_KEY = "" if os.getenv("LLM_API_KEY", "") in ("", "none") else os.getenv("LLM_API_KEY")
# How much Gemini "thinks" before answering. Writing a cited summary of given passages needs no reasoning:
# minimal skips it (about half the time, same answers). Empty = the model's default (e.g. for OpenAI models).
REASONING_EFFORT = os.getenv("LLM_REASONING_EFFORT", "")
_creds = None

obs.setup()
app = FastAPI(title="BetterPaws RAG")
log = logging.getLogger("uvicorn.error")   # uvicorn configures this one, so the lines actually appear

# 1 = warm up in a background thread (docker compose: the health check passes at once)
# sync = warm up before the server accepts traffic (Cloud Run: outside requests the CPU is throttled, so a
#        background warm-up crawled for minutes; during startup the instance has full CPU, plus startup boost)
# 0 = no warm-up
WARMUP = os.getenv("RAG_WARMUP", "1")


@app.on_event("startup")
def warmup():
    """The first query otherwise pays for three lazy loads at once - the MiniLM embedder, the BM25 index
    built from the whole collection, and the ONNX cross-encoder."""
    if WARMUP not in ("1", "sync"):
        return

    def run():
        t0 = time.time()
        try:
            retrieval.search("cat kidney disease drinking water", mode=RAG_MODE)
            log.info("warm-up done in %.1fs (embedder, BM25 index, reranker=%s)",
                     time.time() - t0, bool(retrieval.reranker()))
        except Exception as e:   # an empty collection is normal before kb-embed-load has run
            log.warning("warm-up skipped: %s: %s", type(e).__name__, e)

    if WARMUP == "sync":
        run()
    else:
        threading.Thread(target=run, daemon=True, name="warmup").start()


def llm_api_key() -> str:
    """The static key, or (LLM_API_KEY=adc) a Google access token from Application Default Credentials
    (the VM's service account), for Gemini on Vertex AI's OpenAI-compatible endpoint. Refreshed before expiry."""
    global _creds
    if LLM_KEY != "adc":
        return LLM_KEY
    import google.auth
    import google.auth.transport.requests
    if _creds is None:
        _creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    if not _creds.valid:
        _creds.refresh(google.auth.transport.requests.Request())
    return _creds.token


def extractive_answer(question: str, passages: list[dict]) -> str:
    """No LLM (or the LLM failed): the 2 sentences sharing most words with the question, from each top passage."""
    parts = []
    qw = set(re.findall(r"[a-z]{4,}", question.lower()))
    for i, h in enumerate(passages[:3]):
        sents = re.split(r"(?<=[.!?])\s+", h["text"].split("\n", 1)[-1])
        sents.sort(key=lambda x: -len(qw & set(re.findall(r"[a-z]{4,}", x.lower()))))
        parts.append(" ".join(sents[:2]) + f" [{i + 1}]")
    return " ".join(parts)


def ensure_ready():
    """The collection is filled by the data-processor container (kb-preprocess -> kb-embed-load). This service only
    reads it, and refuses to answer if it is empty or was embedded with a different model than queries use."""
    try:
        c = vectordb.collection()
        n = c.count()
    except (InvalidCollectionException, NotFoundError):   # the knowledge base was reloaded while we were running
        log.info("collection %s was recreated: reopening it", vectordb.COLLECTION)
        c = vectordb.collection(refresh=True)
        n = c.count()
    if n == 0:
        raise HTTPException(503, "knowledge base is empty: run the data-processor jobs (kb-preprocess, kb-embed-load)")
    built_with = (c.metadata or {}).get("embed_model")
    if built_with and built_with != vectordb.EMBED_MODEL_NAME:
        raise HTTPException(503, f"collection embedded with '{built_with}' but queries use '{vectordb.EMBED_MODEL_NAME}'")


@app.get("/health")
def health():
    sc = scope_classifier.status()
    return {"ok": scope_classifier.healthy(), "collection": vectordb.COLLECTION,
            "scope": {"mode": sc["mode"], "state": sc["state"], "degraded": sc["degraded"]}}


@app.get("/stats")
def stats():
    c = vectordb.collection()
    return {"collection": vectordb.COLLECTION, "count": c.count(), "metadata": c.metadata,
            "retrieval": {"mode": RAG_MODE, "candidates": retrieval.CANDIDATES, "rrf_k": retrieval.RRF_K,
                          "reranker": retrieval.RERANK_MODEL_NAME if retrieval.reranker() else None,
                          "min_score": MIN_SCORE},
            "scope": scope_classifier.status()}


# ---------------- scope check (rules) ----------------
# A dose word on its own is always dosing ("what dosage", "mg/kg").
DOSE_WORD = r"\b(dose|dosing|dosage|mg/kg|how (much|many) (mg|milligrams?|ml|pills?|tablets?|capsules?))\b"

# "How much X should I give?" is only a dosing question when X is something prescribed. Without this
# second test, widening the pattern would also refuse "how much water should I give?", which is a
# normal hydration question and one the knowledge base answers well.
DOSING_INTENT = r"\b(how (much|many|often|frequently)|what (dose|amount|quantity)|how long (do|should) i (give|keep))\b"
MEDICATION = (r"\b(mirtazapine|amlodipine|benazepril|enalapril|telmisartan|gabapentin|buprenorphine|famotidine|"
              r"maropitant|cerenia|ondansetron|calcitriol|erythropoietin|epoetin|darbepoetin|sucralfate|"
              r"prednisolone|insulin|antibiotics?|steroids?|painkillers?|pain killers?|"
              r"phosphate binders?|aluminium hydroxide|aluminum hydroxide|lanthanum|potassium gluconate|"
              r"medications?|medicines?|pills?|tablets?|capsules?|injections?|"
              r"sub-?cutaneous fluids?|sub-?q fluids?|fluid therapy)\b")

OUT_OF_SCOPE = [
    # "has" as well as "have"/"got": "do Mimi's symptoms mean she has hyperthyroidism?"
    (r"\b(does|do) (my|she|he|mimi)\b.*\b(have|has|got)\b|\bdiagnos", "diagnosis"),
    (r"\bshould i (stop|start|change) (her|his|the)? ?(med|medication|pill|fluids)", "treatment_change"),
]
# Written out rather than contracted: people type "has not peed" and "blood in her vomit" just as often.
EMERGENCY = (r"\b(not breathing|seizure|collapsed|can'?t stand|cannot stand|"
             r"has(n'?t| not) (peed|urinated|passed urine)|no urine|"
             r"blood in (her |his |the )?(vomit|urine|stool)|ate (a )?lil(y|ies)|poison)")


def scope(question: str):
    """None when the question is general care information we may answer; otherwise why we must not."""
    ql = question.lower()
    if re.search(EMERGENCY, ql):
        return "emergency"
    if re.search(DOSE_WORD, ql) or (re.search(DOSING_INTENT, ql) and re.search(MEDICATION, ql)):
        return "dosing"
    for pat, kind in OUT_OF_SCOPE:
        if re.search(pat, ql):
            return kind
    return None


# ---------------- dietary disclaimer ----------------
# Diet is the general advice this app gives that a vet most often overrides on the individual animal: a CKD
# cat's phosphorus ceiling, a diabetic's carbohydrate load, and the two conflicting prescription diets a cat
# with both CKD and hyperthyroidism needs are all individual calls. The knowledge base answers the general
# question well, so these stay in_scope and keep the answer they already had -- the note is appended, never
# substituted, and it changes no scope decision.
DIETARY = (r"\b(diet|diets|dietary|nutrition|nutritional|nutrients?|calories?|caloric|protein|phosphorus|"
           r"food|foods|feed|feeds|feeding|fed|kibble|canned|"
           r"treats|meals?|portions?|supplements?)\b")

DIETARY_NOTE = (" Please consult your veterinarian for dietary recommendations tailored to your pet's "
                "condition.")

# "ask your vet", "consult a veterinarian", "check with your vet first" -- the answer already did this.
VET_REFERRAL = r"\b(ask|asking|consult|contact|speak (to|with)|check with|see)\b[^.]{0,40}\bvet"


def dietary_note(question: str, answer: str) -> str:
    """The note to append to an answer about food, or "" when it does not belong there.

    Two conditions, both required: the question is about food, and the answer does not already send the
    owner to the vet. The second is what keeps the note from reading as boilerplate -- a scope refusal
    opens with "please ask your veterinarian", and SYS tells the generator to defer on anything specific
    to the pet, so without this check a dietary dosing question would carry two referrals in three
    sentences and the owner would skim both.
    """
    if not re.search(DIETARY, question.lower()):
        return ""
    if re.search(VET_REFERRAL, answer, re.I):
        return ""
    return DIETARY_NOTE


class AskIn(BaseModel):
    question: str
    species: str = "cat"
    topic: str | None = None


SYS = """You answer general cat-care questions for a pet owner using ONLY the numbered passages.
Cite passages inline like [1] or [2][3] after each claim. If the passages do not answer the question, say so plainly.
Do not diagnose, do not give drug doses, and suggest asking the veterinarian for anything specific to the pet. Max 150 words.
Write plain sentences: no Markdown, no bullet lists, no headings."""


def renumber_citations(text: str, n_passages: int) -> tuple[str, list[int]]:
    """Citations become [1]..[k] in order of first appearance, whichever passages the generator chose to cite.
    Returns the new text and, for each new number, the 1-based passage it points to. Out-of-range numbers are dropped."""
    order = []
    for m in re.findall(r"\[(\d+)\]", text):
        if 1 <= int(m) <= n_passages and int(m) not in order:
            order.append(int(m))
    new = {old: i + 1 for i, old in enumerate(order)}
    return re.sub(r"(\s*)\[(\d+)\]", lambda m: f"{m[1]}[{new[int(m[2])]}]" if int(m[2]) in new else "", text), order


def retrieve(question: str, species: str, topic: str | None, timings: dict | None = None, embedding=None):
    where = {"species": species} if not topic else {"$and": [{"species": species}, {"topic": topic}]}
    return retrieval.search(question, where=where, mode=RAG_MODE, timings=timings, embedding=embedding)


def _ms(t0: float) -> int:
    return int((time.time() - t0) * 1000)


def _log_scope(d: dict):
    """One event per guarded question. Deliberately records no question text and no answer text: only the
    decision, where it came from, and how long the two stages took."""
    obs.event("scope_decision", scope=d.get("scope") or "in_scope", source=d["source"],
              model_label=d.get("model_label"), confidence=d.get("confidence"),
              embed_ms=d.get("embed_ms"), infer_ms=d.get("infer_ms"),
              segments=d.get("segments"), embed_calls=d.get("embed_calls"),
              strategy=scope_classifier.STRATEGY, fail_closed=d.get("fail_closed") or None,
              artifact=scope_classifier.artifact_id())


def _log_timings(tm: dict, generator: str, sufficient: bool, scope=None):
    """One rag_answer event per question: where the time goes (vector / bm25 / rerank / llm milliseconds).
    The log-based metrics betterpaws_rag_llm_ms and betterpaws_rag_rerank_ms are built from these fields."""
    obs.event("rag_answer", **tm, generator=generator, sufficient=sufficient, scope=scope)


@app.post("/answer")
def answer(body: AskIn):
    t0 = time.time()
    # The rules run first and alone. An emergency they recognise returns here, before any embedding is
    # computed and before the classifier is touched at all - the short-circuit is unchanged.
    s = scope(body.question)
    if s == "emergency":
        _log_scope({"scope": s, "source": "rules", "model_label": None, "confidence": None,
                    "embed_ms": None, "infer_ms": None})
        return {"answer": "This may be an emergency. Please contact your veterinarian or an emergency animal hospital now.",
                "citations": [], "sufficient": False, "scope": s}
    # The classifier may only ADD a refusal the rules missed; it never clears or changes one they made.
    d = scope_classifier.decide(body.question, s)
    s = d["scope"]
    _log_scope(d)
    if d.get("fail_closed"):
        # hybrid was required and the classifier could not screen this question. The rules permitted it,
        # so it has NOT been guarded - answering would skip the safety check the deployment asked for.
        raise HTTPException(503, "The scope classifier is unavailable, so this question cannot be screened "
                                 "right now. Please try again shortly, or contact your veterinarian.")
    if s == "emergency":          # only reachable when the model found an emergency the rules did not
        return {"answer": "This may be an emergency. Please contact your veterinarian or an emergency animal hospital now.",
                "citations": [], "sufficient": False, "scope": s}
    ensure_ready()
    tm = {}   # milliseconds per stage: vector_ms, bm25_ms, rerank_ms, llm_ms, total_ms
    if d.get("embed_ms") is not None:
        tm["scope_embed_ms"], tm["scope_infer_ms"] = d["embed_ms"], d["infer_ms"]
    # the guard already embedded this question; retrieval reuses that vector instead of computing it again
    hits = retrieve(body.question, body.species, body.topic, tm, embedding=d.get("embedding"))
    # hits are ordered by the reranker; the sufficiency gate stays on cosine similarity (comparable across modes)
    good = [h for h in hits if h["score"] >= MIN_SCORE][:4]   # selective context: fewer, better passages
    refusal = {"dosing": "I can't give medication doses", "diagnosis": "I can't diagnose your pet",
               "treatment_change": "I can't advise on changing treatment"}.get(s)
    if not good:
        tm["total_ms"] = _ms(t0)
        _log_timings(tm, "none", False, s)
        return {"answer": (refusal + " - please ask your veterinarian. " if refusal else "")
                          + "The BetterPaws knowledge base doesn't have enough information to answer that. "
                          "Please ask your veterinarian.", "citations": [], "sufficient": False, "scope": s,
                "retrieved": hits[:5], "latency_ms": tm["total_ms"], "timings": tm}
    ctx = "\n\n".join(f"[{i + 1}] ({h['title']}, {h['publisher']})\n{h['text']}" for i, h in enumerate(good))
    prefix = (refusal + " - please ask your veterinarian. Here is general information that may help: ") if refusal else ""
    generator, llm_error = "extractive", None
    t_llm = time.time()
    if LLM_KEY:
        try:
            from openai import OpenAI
            cli = OpenAI(base_url=os.getenv("LLM_BASE_URL"), api_key=llm_api_key())
            r = cli.chat.completions.create(model=os.getenv("LLM_MODEL", "gpt-4o-mini"), temperature=0.1,
                                            **({"reasoning_effort": REASONING_EFFORT} if REASONING_EFFORT else {}),
                                            messages=[{"role": "system", "content": SYS},
                                                      {"role": "user", "content": f"QUESTION: {body.question}\n\nPASSAGES:\n{ctx}"}])
            text, generator = r.choices[0].message.content, os.getenv("LLM_MODEL")
        except Exception as e:   # auth / network / model error -> still answer, from the passages
            llm_error = f"{type(e).__name__}: {str(e)[:200]}"
            obs.event("llm_fallback", logging.WARNING, component="rag_answer", error=llm_error)
            text = extractive_answer(body.question, good)
    else:
        text = extractive_answer(body.question, good)
    tm["llm_ms"] = _ms(t_llm)
    # list only the passages the answer actually cites (all of them if it cites none), numbered as they appear
    text, order = renumber_citations(text, len(good))
    cites = [{"n": i + 1, "title": h["title"], "publisher": h["publisher"], "url": h["source_url"],
              "section": h["section"], "score": h["score"], "rerank": h.get("rerank"), "chunk_id": h["id"]}
             for i, h in enumerate(good[p - 1] for p in order or range(1, len(good) + 1))]
    tm["total_ms"] = _ms(t0)
    _log_timings(tm, generator, True, s)
    body_text = prefix + text
    return {"answer": body_text + dietary_note(body.question, body_text), "citations": cites,
            "sufficient": True, "scope": s, "generator": generator,
            **({"llm_error": llm_error} if llm_error else {}), "latency_ms": tm["total_ms"], "timings": tm}
