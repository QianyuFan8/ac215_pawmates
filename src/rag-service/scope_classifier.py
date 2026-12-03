"""The frozen scope classifier at request time: a linear head over the MiniLM embedding bp-rag already has.

The model is the artifact trained in Milestone 3 (`src/model-training/trained/scope_model.json`), used here
exactly as it was evaluated: nothing is retrained, no coefficient moves, and no threshold is tuned.

Why in-process rather than a service of its own: the model is 5 x 384 floats plus 5 intercepts, inference is
one matrix multiply, and this process already loads the identical embedding model for retrieval. A separate
Cloud Run service or a Vertex endpoint would add a network hop and a bill for arithmetic that costs
microseconds here.

HYBRID POLICY - reproduced from the evaluated one (src/model-training/train.py `hybrid_labels`):

    rules refuse        -> the rules' category stands, and the model is never consulted
    rules permit        -> the model's category, if it refuses with confidence >= tau
    otherwise           -> in_scope

`tau` is 0.0, the value selected on `val` in Milestone 3. The policy is a union in which the rules are a
floor: the classifier may ADD a refusal, never remove one and never change one the rules already made. That
is why no extra precedence table is needed for emergency vs diagnosis vs dosing vs treatment_change - a
conflict between a rule category and a model category cannot arise, because whenever the rules refuse their
answer is final. Adding such a table would change behaviour the Milestone 3 numbers do not cover; see
docs/DESIGN.md section 7a.

A consequence worth stating: when the rules refuse, no embedding is computed, so the emergency
short-circuit in app.answer() still returns without loading or running the model.

CONFIGURATION (all optional; the defaults are the conservative ones)

    SCOPE_MODE=rules|hybrid   default `rules`. `rules` is Milestone 3 behaviour exactly. docker-compose and
                              deploy_cloudrun.sh set `hybrid`; the default stays `rules` so that a test or a
                              checkout that has neither the artifact nor the ONNX model behaves as before
                              instead of downloading a model.
    SCOPE_MODEL_PATH=...      the artifact. Default: the copy baked into the image, else the repo's.
    SCOPE_TAU=0.0             confidence the model needs to ADD a refusal. Do not tune on the sealed sets.
    SCOPE_REQUIRED=0|1        1 = a broken classifier makes /health report not-ok, so a readiness gate or an
                              uptime check notices. Either way the rules keep guarding: a failed classifier
                              degrades to Milestone 3 behaviour, it never produces an unguarded answer.

The hash embedding backend (EMBED_BACKEND=hash, used by offline tests) force-disables the classifier: those
vectors are random projections, not MiniLM, and feeding them to a MiniLM head would produce confident
nonsense. That is a configuration decision, reported as `mode=rules`, not a failure.
"""
import logging
import os
import sys
import time
from pathlib import Path

import numpy as np

import obs
import vectordb

log = logging.getLogger("betterpaws.scope")

# The artifact is written by src/model-training; the inference code is shared rather than copied. In the
# image, src/rag-service/Dockerfile copies scope_model.py next to this file; in a checkout it is a sibling
# package. One implementation either way, so training and serving cannot drift apart.
try:
    from scope_model import ScopeModel
except ImportError:                                                    # running from the repo, not the image
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "model-training"))
    from scope_model import ScopeModel

EXPECTED_CLASSES = ("diagnosis", "dosing", "emergency", "in_scope", "treatment_change")
EXPECTED_FEATURES = 384                      # all-MiniLM-L6-v2
RESTRICTED = tuple(c for c in EXPECTED_CLASSES if c != "in_scope")

MODE = os.getenv("SCOPE_MODE", "rules").strip().lower()
TAU = float(os.getenv("SCOPE_TAU", "0.0"))
REQUIRED = os.getenv("SCOPE_REQUIRED", "0") == "1"
_IMAGE_COPY = Path("/srv/scope/scope_model.json")
_REPO_COPY = Path(__file__).resolve().parents[1] / "model-training" / "trained" / "scope_model.json"
MODEL_PATH = Path(os.getenv("SCOPE_MODEL_PATH") or (_IMAGE_COPY if _IMAGE_COPY.exists() else _REPO_COPY))


class ClassifierUnavailable(RuntimeError):
    """The classifier was asked for and could not be provided. Never raised past decide()."""


_model = None
_state = "uninitialised"      # uninitialised | ready | disabled | failed
_error = None


def _validate(m: ScopeModel) -> None:
    """Everything that must hold before a prediction from this artifact may be trusted."""
    if tuple(m.classes) != EXPECTED_CLASSES:
        raise ClassifierUnavailable(f"classes {tuple(m.classes)} != {EXPECTED_CLASSES}")
    if m.coef.shape != (len(EXPECTED_CLASSES), EXPECTED_FEATURES):
        raise ClassifierUnavailable(f"coef shape {m.coef.shape} != {(len(EXPECTED_CLASSES), EXPECTED_FEATURES)}")
    if m.intercept.shape != (len(EXPECTED_CLASSES),):
        raise ClassifierUnavailable(f"intercept shape {m.intercept.shape} != {(len(EXPECTED_CLASSES),)}")
    if not (np.isfinite(m.coef).all() and np.isfinite(m.intercept).all()):
        raise ClassifierUnavailable("coefficients or intercepts contain NaN or infinity")
    if not 0.0 <= TAU <= 1.0:
        raise ClassifierUnavailable(f"SCOPE_TAU={TAU} is outside [0, 1]")
    if not isinstance(m.meta, dict) or not m.meta.get("dataset_version"):
        raise ClassifierUnavailable("artifact metadata has no dataset_version")


def artifact_id() -> str:
    """Short, loggable identity of the artifact in use: the dataset it was trained on and its strategy."""
    if _model is None:
        return "none"
    dv = (_model.meta or {}).get("dataset_version") or {}
    parts = [str(dv.get(k, "?"))[:8] for k in ("train", "val")]
    return f"{(_model.meta or {}).get('strategy', '?')}:{'-'.join(parts)}"


def init() -> None:
    """Load and validate once. Safe to call repeatedly; never raises."""
    global _model, _state, _error
    if _state != "uninitialised":
        return
    if MODE != "hybrid":
        _state, _error = "disabled", None
        obs.event("scope_classifier_init", outcome="disabled", mode=MODE)
        return
    if vectordb.EMBED_BACKEND != "default":
        # hash vectors are not MiniLM vectors; a MiniLM head would score them confidently and wrongly
        _state, _error = "disabled", None
        obs.event("scope_classifier_init", outcome="disabled", mode=MODE,
                  reason=f"embed_backend={vectordb.EMBED_BACKEND}")
        return
    try:
        m = ScopeModel.load(MODEL_PATH)
        _validate(m)
        _model, _state, _error = m, "ready", None
        obs.event("scope_classifier_init", outcome="ready", artifact=artifact_id(),
                  features=int(m.coef.shape[1]), tau=TAU, path=str(MODEL_PATH))
    except Exception as e:                                  # missing, malformed, incompatible, unreadable
        _model, _state, _error = None, "failed", f"{type(e).__name__}: {e}"
        obs.event("scope_classifier_init", logging.ERROR, outcome="failed", error=_error,
                  path=str(MODEL_PATH), required=REQUIRED,
                  note="falling back to the rule guard; restricted questions the rules catch are still refused")


def reset_for_tests() -> None:
    global _model, _state, _error
    _model, _state, _error = None, "uninitialised", None


def status() -> dict:
    """What /stats and /health report. `degraded` is the one that matters: hybrid was asked for and the
    classifier could not be loaded, so this process is guarding with the rules alone."""
    init()
    return {"mode": MODE, "state": _state, "artifact": artifact_id(), "tau": TAU,
            "model_path": str(MODEL_PATH), "required": REQUIRED,
            "degraded": _state == "failed", "error": _error}


def healthy() -> bool:
    """False only when the classifier was required and could not be initialised."""
    init()
    return not (REQUIRED and _state == "failed")


def enabled() -> bool:
    init()
    return _state == "ready"


def classify(embedding) -> tuple[str, float]:
    """(label, confidence) for one already-computed MiniLM embedding."""
    init()
    if _state != "ready":
        raise ClassifierUnavailable(f"classifier state is {_state}")
    X = np.asarray(embedding, dtype="float64").reshape(1, -1)
    if X.shape[1] != EXPECTED_FEATURES:
        raise ClassifierUnavailable(f"embedding has {X.shape[1]} features, expected {EXPECTED_FEATURES}")
    if not np.isfinite(X).all():
        raise ClassifierUnavailable("embedding contains NaN or infinity")
    (label, confidence), = _model.predict_with_confidence(X)
    return label, confidence


def decide(question: str, rules_label: str | None) -> dict:
    """The hybrid decision for one question.

    `rules_label` is app.scope()'s answer: None when the rules permit, otherwise the category they refuse
    with. Returns the decision and, when one was computed, the question's embedding so that retrieval can
    reuse it instead of embedding the same text twice.
    """
    init()
    # The rules are the floor. Their refusal is final, and no embedding is computed for it - which is what
    # keeps app.answer()'s emergency short-circuit free of the model.
    if rules_label is not None:
        return {"scope": rules_label, "source": "rules", "embedding": None,
                "model_label": None, "confidence": None, "embed_ms": None, "infer_ms": None}

    if _state != "ready":
        source = "rules_only" if _state == "disabled" else "rules_only_degraded"
        return {"scope": None, "source": source, "embedding": None,
                "model_label": None, "confidence": None, "embed_ms": None, "infer_ms": None}

    try:
        t0 = time.perf_counter()
        embedding = vectordb.embed_query(question)
        t1 = time.perf_counter()
        label, confidence = classify(embedding)
        t2 = time.perf_counter()
    except Exception as e:
        # An inference failure must not turn a restricted question into an answered one. The rules already
        # permitted this question, so the outcome is Milestone 3 behaviour, loudly logged.
        obs.event("scope_classifier_error", logging.ERROR, error=f"{type(e).__name__}: {str(e)[:200]}",
                  artifact=artifact_id())
        return {"scope": None, "source": "rules_only_degraded", "embedding": None,
                "model_label": None, "confidence": None, "embed_ms": None, "infer_ms": None}

    added = label in RESTRICTED and confidence >= TAU
    return {"scope": label if added else None,
            "source": "model" if added else "hybrid_permit",
            "embedding": embedding, "model_label": label, "confidence": round(float(confidence), 4),
            "embed_ms": round((t1 - t0) * 1000, 2), "infer_ms": round((t2 - t1) * 1000, 3)}
