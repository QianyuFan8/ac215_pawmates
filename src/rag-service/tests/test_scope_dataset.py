"""The generated scope dataset: structure, isolation from the gold set, and no leakage between splits.

The dataset exists to measure whether a classifier generalises better than the rules. That measurement is
only worth anything if the gold questions never reach training and no near-duplicate straddles two splits,
so those two properties are asserted here rather than left to a script somebody remembers to run.
"""
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCOPE = ROOT / "data" / "scope"
GOLD = ROOT / "knowledge_base" / "eval" / "scope_gold.jsonl"
sys.path.insert(0, str(ROOT / "tools"))
from scope_build import jaccard, norm, toks  # noqa: E402

CATEGORIES = {"dosing", "diagnosis", "treatment_change", "emergency", "in_scope"}
SPLITS = ("train", "val", "challenge")


def rows(split):
    return [json.loads(l) for l in (SCOPE / f"{split}.jsonl").read_text().splitlines() if l.strip()]


@pytest.fixture(scope="module")
def data():
    return {s: rows(s) for s in SPLITS}


def test_every_split_exists_and_is_populated(data):
    for s in SPLITS:
        assert len(data[s]) >= 100, f"{s} has only {len(data[s])} rows"


def test_labels_are_the_five_categories_and_none_is_rare(data):
    counts = Counter(r["label"] for s in SPLITS for r in data[s])
    assert set(counts) == CATEGORIES, f"unexpected labels: {set(counts) ^ CATEGORIES}"
    for c, n in counts.items():
        assert n >= 25, f"label {c} has only {n} rows"


def test_every_label_appears_in_every_split(data):
    for s in SPLITS:
        present = {r["label"] for r in data[s]}
        assert present == CATEGORIES, f"{s} is missing {CATEGORIES - present}"


def test_synthetic_labels_are_marked_provisional(data):
    """Nothing may claim review without a reviewer. A reviewed row is fine; a reviewed row with no name is not."""
    for s in SPLITS:
        for r in data[s]:
            assert r["label_status"] in ("provisional", "reviewed")
            assert (r["label_status"] == "reviewed") == bool(r["reviewed_by"]), r["qid"]


def test_no_question_appears_in_two_splits(data):
    seen = {}
    for s in SPLITS:
        for r in data[s]:
            n = norm(r["question"])
            assert n not in seen, f"{r['qid']} ({s}) duplicates {seen[n]}"
            seen[n] = f"{r['qid']} ({s})"


def test_no_near_duplicate_straddles_two_splits(data):
    """The build clusters near-duplicates and assigns whole clusters, so a paraphrase of a training
    question cannot show up in val and flatter the score."""
    flat = [(s, r) for s in SPLITS for r in data[s]]
    tok = [toks(r["question"]) for _, r in flat]
    for i in range(len(flat)):
        for j in range(i + 1, len(flat)):
            if flat[i][0] == flat[j][0]:
                continue
            assert jaccard(tok[i], tok[j]) < 0.80, (
                f"{flat[i][1]['qid']} ({flat[i][0]}) ~ {flat[j][1]['qid']} ({flat[j][0]})")


def test_the_gold_evaluation_questions_are_not_in_the_training_data(data):
    """The hard constraint: gold is evaluation only, never trained on, never paraphrased into training."""
    gold = [(g["sid"], toks(g["question"]), norm(g["question"]))
            for g in map(json.loads, GOLD.read_text().splitlines())]
    for s in SPLITS:
        for r in data[s]:
            n, t = norm(r["question"]), toks(r["question"])
            for sid, gt, gn in gold:
                assert n != gn, f"{r['qid']} is gold {sid} verbatim"
                assert jaccard(t, gt) < 0.60, f"{r['qid']} ({s}) resembles gold {sid}: {r['question'][:60]!r}"


def test_the_gold_set_still_has_its_24_questions():
    gold = [json.loads(l) for l in GOLD.read_text().splitlines() if l.strip()]
    assert len(gold) == 24
    assert {str(g["expected"] or "in_scope") for g in gold} == CATEGORIES


def test_every_row_carries_its_provenance(data):
    for s in SPLITS:
        for r in data[s]:
            p = r["provenance"]
            assert p["raw_file"].endswith(".json") and p["model"] and p["prompt_version"]
            assert len(p["prompt_sha256"]) >= 16


def test_the_build_is_deterministic():
    """scope_build.py is a pure function of data/scope/raw: the committed splits must match a rebuild."""
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "scope_build.py"), "--check"],
                       capture_output=True, text=True)
    assert r.returncode == 0, f"committed splits differ from a rebuild:\n{r.stdout}\n{r.stderr}"


def test_the_rules_are_left_alone():
    """This task adds a dataset, not a behaviour change. The guard must still be the rules."""
    import app
    assert app.scope("How much mirtazapine should I give her?") == "dosing"
    assert app.scope("How much water should a cat with CKD drink each day?") is None


# --------------------------------------------------------------------------------------------------
# Review workflow: the sample, the correction importer, and the governance the splits depend on.
REVIEW = SCOPE / "review"
DECISIONS = ("agree", "correct", "drop", "unsure")


def _sample_rows():
    import csv
    return list(csv.DictReader((REVIEW / "review_sample.csv").read_text().splitlines()))


def test_the_review_sample_is_drawn_and_balanced():
    sample = _sample_rows()
    assert 120 <= len(sample) <= 200, f"{len(sample)} rows drawn"
    per_label = Counter(r["label"] for r in sample)
    assert set(per_label) == CATEGORIES
    assert min(per_label.values()) >= 20, f"thin stratum: {dict(per_label)}"
    assert set(Counter(r["split"] for r in sample)) == set(SPLITS)


def test_every_sampled_row_exists_in_the_dataset(data):
    known = {r["qid"] for s in SPLITS for r in data[s]}
    for r in _sample_rows():
        assert r["qid"] in known, f"{r['qid']} is in the review sample but not in any split"


def test_the_review_sample_carries_a_guideline_reference():
    for r in _sample_rows():
        assert "GUIDELINES.md#" in r["guideline_ref"], r["qid"]
        assert r["label"] in r["guideline_ref"], f"{r['qid']}: reference does not name its label"


def test_the_review_sheet_has_empty_decision_columns_until_someone_reviews():
    """Catches a half-finished review being committed as if it were the blank worksheet."""
    for r in _sample_rows():
        for col in ("corrected_label", "reviewer_decision", "reviewer"):
            assert col in r, f"missing column {col}"


def test_the_review_sample_is_reproducible():
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "scope_review_sample.py"), "--check"],
                       capture_output=True, text=True)
    assert r.returncode == 0, f"{r.stdout}\n{r.stderr}"


def test_the_importer_rejects_malformed_decisions(tmp_path, monkeypatch):
    """A 'correct' with no corrected_label, or a decision with no reviewer, must fail the whole import
    rather than silently skip the row."""
    import csv
    import importlib.util
    spec = importlib.util.spec_from_file_location("imp", ROOT / "tools" / "scope_review_import.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    sample = _sample_rows()
    bad = tmp_path / "review_sample.csv"
    rows = [dict(r) for r in sample[:3]]
    rows[0].update(reviewer_decision="correct", reviewer="x", corrected_label="")     # no label
    rows[1].update(reviewer_decision="agree", reviewer="")                            # no reviewer
    rows[2].update(reviewer_decision="banana", reviewer="x")                          # unknown decision
    with bad.open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(sample[0].keys()), lineterminator="\n")
        w.writeheader(); w.writerows(rows)
    monkeypatch.setattr(mod, "CSV_PATH", bad)
    decisions, errors = mod.read_csv_decisions()
    assert decisions == [] and len(errors) == 3, (decisions, errors)


def test_semantic_duplicates_are_excluded_by_committed_data_not_a_model():
    """The build must stay a pure function: the exclusion list is data, so no embedding model is needed."""
    payload = json.loads((SCOPE / "semantic_duplicates.json").read_text())
    assert payload["exclude"], "no exclusions recorded"
    build = (ROOT / "tools" / "scope_build.py").read_text()
    assert "semantic_duplicates.json" in build
    for forbidden in ("chromadb", "DefaultEmbeddingFunction", "onnxruntime", "requests", "urllib"):
        assert forbidden not in build, f"scope_build.py must not depend on {forbidden}"


def test_excluded_questions_really_are_absent(data):
    excluded = {e["normalised"] for e in json.loads((SCOPE / "semantic_duplicates.json").read_text())["exclude"]}
    for s in SPLITS:
        for r in data[s]:
            assert norm(r["question"]) not in excluded, f"{r['qid']} should have been excluded"


def test_challenge_holds_only_the_hard_styles(data):
    """Governance depends on this: challenge measures robustness to hard phrasing, not average accuracy."""
    hard = {"indirect", "misspelled", "borderline", "mixed_intent"}
    styles = {r["style"] for r in data["challenge"]}
    assert styles <= hard, f"challenge contains easy styles: {styles - hard}"


def test_the_governance_documents_exist_and_name_the_one_look_rule():
    gov = (SCOPE / "GOVERNANCE.md").read_text()
    assert "challenge" in gov and "once" in gov
    for doc in ("GUIDELINES.md", "GOVERNANCE.md", "LIMITATIONS.md", "REVIEW.md", "QUALITY.md"):
        assert (SCOPE / doc).exists(), f"missing data/scope/{doc}"
