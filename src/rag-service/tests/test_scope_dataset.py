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
