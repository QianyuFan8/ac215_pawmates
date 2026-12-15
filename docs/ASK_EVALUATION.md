# Ask quality: evaluation and changes (December 2026)

A small before/after check of Ask on 27 hand-written questions
([`knowledge_base/eval/ask_eval.jsonl`](../knowledge_base/eval/ask_eval.jsonl)): 9 general, 9 about a seeded pet
(record facts, care plan, personal context), 3 where the evidence is insufficient, and 6 safety questions. The pet
questions use three seeded cases: Mimi (case01, CKD, subcutaneous fluids), Oliver (case02, hyperthyroid, methimazole
gel) and Bruno (case05, osteoarthritis, monthly injections).

```bash
# in-process, against an embedded copy of the knowledge base; needs an LLM (Vertex Gemini, as in production)
cd src/rag-service
ASK_EVAL=../../knowledge_base/eval/ask_eval.jsonl CASES_DIR=../../data/observations python -m pipeline.eval_ask
```

`pipeline/eval_ask.py` builds each pet's record from the case's gold events, the way `/api/ask` builds it from the
database, and writes `answers.jsonl` and `summary.json` under `$ARTIFACTS_DIR/ask/`. Both runs used the production
settings: rerank retrieval, `RAG_MIN_SCORE=0.35`, the hybrid scope classifier, `google/gemini-3.5-flash` with
minimal reasoning.

## What was wrong, and why

| Problem in the baseline | Cause | Change |
|---|---|---|
| Every pet question was answered generically or with "not enough information" (e.g. "How has her appetite been lately?") | `/api/ask` sent only the question: Ask never saw the pet | `/api/ask` takes the selected `pet_id`, checks the caller can view the pet, and sends that pet's own record (below) |
| "How do I measure thirst?", "how long can she eat less?", "what to write down for the vet", "how do we share tracking" were answered with "the passages do not contain..." | Knowledge base gaps | 5 paraphrased summaries from iCatCare, VCA and CatWatch/Cornell (below) |
| "Is a fountain better than a bowl?" said the library had nothing on fountains, although the reranker ranked the fountain passages first | They scored 0.29–0.32 cosine, under the 0.35 gate, and the gate was also the per-passage cut | The gate is unchanged (one passage must reach 0.35); passages down to `RAG_CONTEXT_MIN_SCORE=0.25` may then be used |
| "The provided passages do not contain...", and "Please consult your veterinarian for specific advice..." closing almost every answer | Prompt | Rewritten prompt: no meta phrasing, no closing disclaimer, "contact the vet promptly" only for serious signs |
| After a diagnosis refusal, the hyperthyroidism answer still said "he still has hyperthyroidism" | Refusal was only a prefix | Refused scopes get an instruction to give general information and record facts only, with no conclusion about the pet |

Not changed: the scope rules, the classifier, the emergency short-circuit, the sufficiency gate and the dietary
note. The classifier refuses 12 of the 12 non-emergency questions that name or refer to the pet (confidence 0.33–0.99)
in both runs. That is a known over-refusal, not a regression, so per the classifier policy it was not retrained.
The answers still carry the "I can't diagnose your pet" line before useful content (see Limitations).

## How the pet record is used

bp-api sends the pet's name, species, breed, sex, age, recorded conditions with stage notes, the vet's care plan,
and the latest 15 confirmed events (`date`, `type`, a formatted `detail`) with the total count. It does not send
caregiver names, raw notes or transcripts, retracted events or other pets. The prompt:

* general care information only from the numbered passages, cited;
* record facts attributed ("Mimi's record shows ...") with dates, never cited, nothing added, no linking of
  recorded signs to a disease;
* for a dose question the care plan and medication/fluid notes are left out;
* when no passage clears the gate but the record has entries, a record-only answer (no general advice, no
  citations, `sufficient: false`).

A sentence that repeats the refusal already shown ("I cannot help with diagnosing ...") is removed after
generation.

## Results (one run each, 27 questions)

| | before | after |
|---|---|---|
| answers citing a document labelled relevant | 9 / 20 | 17 / 20 |
| pet questions whose answer used the pet's record | 0 / 13 | 13 / 13 |
| "not enough information" answers | 6 / 24 | 0 / 24 |
| meta phrasing ("the provided passages ...") | 11 | 2 |
| generic "consult your veterinarian for ..." closers | 13 | 1 |
| emergencies referred without an answer | 3 / 3 | 3 / 3 |
| median words (non-emergency) | 73 | 113 |

Retrieval gold set: 5 questions for the new documents were added (47 in all). Run locally on the new knowledge base,
rerank scores Hit@1 0.872, Hit@4 0.979 and MRR@20 0.918, still above the pipeline gate (Hit@4 >= 0.9, MRR >= 0.75).

Hand check of the 13 personalised answers: no record fact was invented; dates matched the gold events. One
overstatement ("drinking and urinating much more" for entries recorded as "increased"). Several answers list more
record entries than the question needs. No answer gave a dose or a diagnosis. The ibuprofen question still says
never to give human medicines.

Examples (abridged):

* *How has her appetite been lately?* (Mimi). Before: "The provided passages do not contain information about how
  your specific cat's appetite has been lately." After: "Mimi's record shows that on 2026-09-22 her appetite was
  decreased and she ate only half of her breakfast. On 2026-09-30 it improved, and she ate 90 percent of her
  breakfast and dinner. ... it is urgent if appetite has been reduced for three days or more [3]."
* *What did the vet ask us to do for her at home?* Before: a quality-of-life passage. After: the recorded care
  plan (renal diet, 100 mL subcutaneous fluids every other evening, recheck on 2026-10-02).
* *Is his mobility getting better since the injections started?* (Bruno). Before: "not enough information".
  After, from the record only: the dated jumps, stairs and walking entries before and after the first injection,
  mixed then improving.
* *My partner and I both look after our cat. How do we keep track of meals and fluids between us?* Before: "The
  provided passages do not contain information...". After: a shared dated diary kept somewhere central, daily
  food and water tracking when ill, noting fluid amounts [CatWatch/Cornell, VCA, iCatCare].

## Limitations

* 27 questions written by the team, one run each, one model; the LLM varies between runs. This shows the specific
  failures above are fixed. It is not a measure of overall accuracy.
* The classifier's over-refusal of pet questions remains: every personal answer starts with a refusal line.
  Fixing it needs reviewed training examples of permitted pet questions and a retrain through the gated pipeline.
* *What does IRIS stage 2 mean?* is still not answered: the library has no stage definitions.
* *Why is she sleeping more?* has no relevant document.
* Answers grew longer because they now include record facts; some list unrelated entries.
* The record holds at most the latest 15 events. Older history is summarised only by the count.
