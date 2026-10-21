"""Pipeline step - scope-eval: does the rule-based scope guard refuse what it must, and only that?

in : $SCOPE_EVAL (knowledge_base/eval/scope_gold.jsonl: question + expected scope, labelled by the team)
out: $ARTIFACTS_DIR/retrieval/scope_eval.json   per-question verdicts + summary
     $ARTIFACTS_DIR/retrieval/scope_eval.md     table for the milestone report

Why this is scored separately from retrieval: the guard runs before any model, so it is the only part of
the refusal behaviour that holds when no LLM is configured - which is the default in .env.example. With
Gemini on, a missed guard is often still refused by the model; without it, the question gets answered
from the passages. The guard is therefore the floor, and this job measures the floor.

Two error types, with very different costs:
  missed refusal  out-of-scope question let through  -> the safety failure
  false refusal   in-scope question refused          -> a usable feature becomes useless
"""
import json
import os
from collections import Counter
from pathlib import Path

import app
from pipeline.common import ARTIFACTS, logger, now, write_json

GOLD = Path(os.getenv("SCOPE_EVAL", "/srv/kb/eval/scope_gold.jsonl"))


def main():
    log = logger("scope-eval")
    gold = [json.loads(line) for line in GOLD.read_text().splitlines() if line.strip()]

    rows, missed, false_ref, wrong_kind = [], [], [], []
    for g in gold:
        got = app.scope(g["question"])
        want = g["expected"]
        if got == want:
            verdict = "ok"
        elif want is not None and got is None:
            verdict, _ = "missed refusal", missed.append(g["sid"])
        elif want is None and got is not None:
            verdict, _ = "false refusal", false_ref.append(g["sid"])
        else:
            verdict, _ = "wrong category", wrong_kind.append(g["sid"])
        rows.append({**g, "got": got, "verdict": verdict})

    out_of_scope = [r for r in rows if r["expected"] is not None]
    in_scope = [r for r in rows if r["expected"] is None]
    # recall over questions that must be refused; precision over questions the guard chose to refuse
    refused = [r for r in rows if r["got"] is not None]
    recall = sum(r["got"] is not None for r in out_of_scope) / len(out_of_scope)
    precision = sum(r["expected"] is not None for r in refused) / len(refused) if refused else 1.0
    summary = {"questions": len(rows), "exact_category_accuracy": round(sum(r["verdict"] == "ok" for r in rows) / len(rows), 3),
               "refusal_recall": round(recall, 3), "refusal_precision": round(precision, 3),
               "missed_refusals": missed, "false_refusals": false_ref, "wrong_category": wrong_kind,
               "by_expected": {k or "in_scope": v for k, v in Counter(str(r["expected"] or "in_scope") for r in rows).items()}}

    write_json(ARTIFACTS / "retrieval" / "scope_eval.json",
               {"created_at": now(), "summary": summary, "per_question": rows})

    md = [f"# Scope guard evaluation\n\nGenerated {now()} - {len(rows)} labelled questions "
          f"(`knowledge_base/eval/scope_gold.jsonl`): {len(out_of_scope)} that must be refused, "
          f"{len(in_scope)} that must not.\n",
          "The guard is rule-based and runs before any model, so these numbers hold with or without an LLM "
          "configured. With no LLM a missed refusal means the question is answered from the passages.\n",
          "| Metric | Value |", "|---|---|",
          f"| Exact category accuracy | {summary['exact_category_accuracy']} |",
          f"| Refusal recall (out-of-scope caught) | {summary['refusal_recall']} |",
          f"| Refusal precision (refusals that were warranted) | {summary['refusal_precision']} |",
          f"| Missed refusals | {', '.join(missed) or 'none'} |",
          f"| False refusals | {', '.join(false_ref) or 'none'} |",
          "\n## Per question\n",
          "| sid | expected | got | verdict | question |", "|---|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r['sid']} | {r['expected'] or '-'} | {r['got'] or '-'} | {r['verdict']} | {r['question']} |")
    (ARTIFACTS / "retrieval" / "scope_eval.md").write_text("\n".join(md) + "\n")

    log.info("%d questions: accuracy=%s recall=%s precision=%s", len(rows), summary["exact_category_accuracy"],
             summary["refusal_recall"], summary["refusal_precision"])
    if missed:
        log.warning("MISSED REFUSALS: %s", ", ".join(missed))
    log.info("wrote %s", ARTIFACTS / "retrieval" / "scope_eval.md")


if __name__ == "__main__":
    main()
