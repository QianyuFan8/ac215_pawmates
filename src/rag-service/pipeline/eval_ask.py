"""Pipeline step - ask-eval: run the Ask answer step on a small set of caregiver questions.

in : $ASK_EVAL (knowledge_base/eval/ask_eval.jsonl: question, category, optional seeded case, relevant docs, expected
     behaviour), the seeded cases ($CASES_DIR, data/observations/caseNN) for the pet record, and the ChromaDB
     collection filled by kb-embed-load
out: $ARTIFACTS_DIR/ask/answers.jsonl   one line per question: answer, scope, cited doc_ids, retrieval hit, words

Answers are scored by hand against the rubric in src/workflow/RAG_RESULTS.md; this step only collects them, with
the automatic checks that need no judgement (did a relevant document reach the cited passages, length, scope).
A pet question gets the case's profile, care plan and latest confirmed events in the shape the API sends
(`pet` in /answer). Event lines here are a plain `key: value` rendering of the gold attributes, close to but not
identical with the API's wording. With an LLM configured every question is one model call: run it sparingly.
"""
import json
import os
from datetime import date
from pathlib import Path

from pipeline.common import ARTIFACTS, logger, write_json

ASK_EVAL = Path(os.getenv("ASK_EVAL", "/srv/kb/eval/ask_eval.jsonl"))
CASES_DIR = Path(os.getenv("CASES_DIR", "/srv/data/observations"))
MAX_EVENTS = 15


def _events(case_dir: Path) -> list[dict]:
    """The final state of each gold event: `new` creates it, `correction` changes fields; conflicts stay open."""
    events: dict[str, dict] = {}
    for line in (case_dir / "events_gold.jsonl").read_text().splitlines():
        for it in json.loads(line)["items"]:
            if it["decision"] == "new":
                events[it["event_id"]] = json.loads(json.dumps(it["event"]))
            elif it["decision"] == "correction" and it["event_id"] in events:
                e = events[it["event_id"]]
                for path, (_, new) in it.get("changes", {}).items():
                    *head, last = path.split(".")
                    tgt = e
                    for h in head:
                        tgt = tgt.setdefault(h, {})
                    tgt[last] = new
            elif it["decision"] == "conflict" and it["event_id"] in events:
                for path, vals in it.get("conflicting_values", {}).items():
                    events[it["event_id"]].setdefault("attributes", {})[path.split(".")[-1] + "_reports"] = vals
    return list(events.values())


def case_pet(case: str, today: date | None = None) -> dict:
    """A seeded case as the `pet` block the API sends: profile, conditions, care plan, latest confirmed events."""
    d = CASES_DIR / case
    p = json.loads((d / "pet_profile.json").read_text())["pet"]
    today = today or date.fromisoformat(json.loads((d / "pet_profile.json").read_text())["scenario_window"]["end"])
    bd = date.fromisoformat(p["birth_date"]) if p.get("birth_date") else None
    evs = sorted(_events(d), key=lambda e: e.get("occurred_start") or "", reverse=True)
    obs = [{"date": (e.get("occurred_start") or "")[:10], "type": e["event_type"],
            "detail": "; ".join(f"{k.replace('_', ' ')}: {v}" for k, v in (e.get("attributes") or {}).items()
                                if not isinstance(v, dict))} for e in evs[:MAX_EVENTS]]
    return {"name": p["name"], "species": p.get("species", "cat"), "breed": p.get("breed"), "sex": p.get("sex"),
            "age_years": (today.year - bd.year - ((today.month, today.day) < (bd.month, bd.day))) if bd else None,
            "conditions": [c["name"] + (f" ({c['stage_note']})" if c.get("stage_note") else "") for c in p.get("conditions", [])],
            "care_plan": p.get("care_plan_from_vet", []), "observations": obs, "observations_total": len(evs),
            "today": today.isoformat()}


def main():
    import app        # the rag service itself, in this process
    log = logger("ask-eval")
    gold = [json.loads(x) for x in ASK_EVAL.read_text().splitlines() if x.strip()]
    takes_pet = "pet" in app.AskIn.model_fields
    out = []
    for g in gold:
        body = {"question": g["question"]}
        if g.get("pet") and takes_pet:
            body["pet"] = case_pet(g["pet"])
        try:
            r = app.answer(app.AskIn(**body))
        except Exception as e:       # a 503 from the scope guard, for example: recorded, not fatal
            r = {"answer": f"ERROR {type(e).__name__}: {getattr(e, 'detail', e)}", "citations": [], "scope": None}
        docs = [c["chunk_id"].split("::")[0] for c in r.get("citations", [])]     # chunk ids are doc_id::NNN
        rel = set(g.get("relevant_docs") or [])
        out.append({"aid": g["aid"], "category": g["category"], "pet": g.get("pet"), "question": g["question"],
                    "answer": r["answer"], "scope": r.get("scope"), "sufficient": r.get("sufficient"),
                    "cited_docs": docs, "relevant_cited": bool(rel & set(docs)) if rel else None,
                    "words": len(r["answer"].split()), "generator": r.get("generator"), "llm_error": r.get("llm_error"),
                    "personalized": r.get("personalized")})
        log.info("%s %-12s scope=%s words=%d relevant_cited=%s", g["aid"], g["category"], r.get("scope"),
                 out[-1]["words"], out[-1]["relevant_cited"])
    path = ARTIFACTS / "ask" / "answers.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in out))
    write_json(ARTIFACTS / "ask" / "summary.json", {
        "n": len(out), "pet_context": takes_pet,
        "relevant_cited": sum(1 for x in out if x["relevant_cited"]),
        "with_relevant_docs": sum(1 for x in out if x["relevant_cited"] is not None),
        "mean_words": round(sum(x["words"] for x in out) / len(out), 1)})
    log.info("wrote %s", path)


if __name__ == "__main__":
    main()
