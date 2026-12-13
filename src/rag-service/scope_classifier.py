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
    SCOPE_MODEL_URI=gs://...  the APPROVED version to use instead (Milestone 5: retrained by CI, gated, stored
                              in the models bucket; the deployment pins one immutable version). Downloaded once
                              at start-up. If it cannot be fetched or fails its checksum, the classifier uses the
                              SCOPE_MODEL_PATH copy (an older approved model) and /stats says so.
    SCOPE_MODEL_SHA256=...    expected sha256 of that file; a mismatch is a failed download, never a load.
    SCOPE_MODEL_VERSION=...   the version's name, reported in /stats and the start-up log.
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
import re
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
# data/scope/GUIDELINES.md, most urgent first. Used to aggregate several clause verdicts.
PRECEDENCE = ("emergency", "dosing", "diagnosis", "treatment_change")

MODE = os.getenv("SCOPE_MODE", "rules").strip().lower()
STRATEGY = os.getenv("SCOPE_STRATEGY", "full").strip().lower()      # full (Phase 2A) | clauses
TAU = float(os.getenv("SCOPE_TAU", "0.0"))
REQUIRED = os.getenv("SCOPE_REQUIRED", "0") == "1"
_IMAGE_COPY = Path("/srv/scope/scope_model.json")
_REPO_COPY = Path(__file__).resolve().parents[1] / "model-training" / "trained" / "scope_model.json"
MODEL_PATH = Path(os.getenv("SCOPE_MODEL_PATH") or (_IMAGE_COPY if _IMAGE_COPY.exists() else _REPO_COPY))
MODEL_URI = os.getenv("SCOPE_MODEL_URI", "").strip()
MODEL_SHA256 = os.getenv("SCOPE_MODEL_SHA256", "").strip().lower()
MODEL_VERSION = os.getenv("SCOPE_MODEL_VERSION", "").strip()
_DOWNLOAD_DIR = Path(os.getenv("SCOPE_MODEL_CACHE", "/tmp"))


def _fetch_gcs(uri: str) -> bytes:
    """Read gs://bucket/object with the pod's own identity (Workload Identity on GKE, ADC elsewhere): no key."""
    import urllib.parse
    if not uri.startswith("gs://") or "/" not in uri[5:]:
        raise ValueError(f"not a gs:// object URI: {uri!r}")
    from google.auth import default
    from google.auth.transport.requests import AuthorizedSession
    bucket, obj = uri[5:].split("/", 1)
    creds, _ = default(scopes=["https://www.googleapis.com/auth/devstorage.read_only"])
    r = AuthorizedSession(creds).get(
        f"https://storage.googleapis.com/storage/v1/b/{bucket}/o/{urllib.parse.quote(obj, safe='')}?alt=media",
        timeout=30)
    r.raise_for_status()
    return r.content


def _approved_copy() -> Path:
    """Download the approved version and check it is byte-for-byte the one that passed the gate."""
    import hashlib
    data = _fetch_gcs(MODEL_URI)
    digest = hashlib.sha256(data).hexdigest()
    if MODEL_SHA256 and digest != MODEL_SHA256:
        raise ClassifierUnavailable(f"sha256 {digest[:12]} != expected {MODEL_SHA256[:12]}")
    path = _DOWNLOAD_DIR / f"scope_model-{digest[:12]}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path



# ---------------------------------------------------------------- clause-aware segmentation
# Split only where a caregiver really has changed subject. Deliberately NOT on a bare " and ": that would
# shatter "blood and urine" or "cats and dogs" into fragments that mean nothing on their own.
_SPLIT = re.compile(
    r"""(?:
          \s*[;?]\s+                                 # hard stop
        | \.\s+(?=[A-Z])                             # sentence boundary
        | \s*,\s*(?=(?:and|but|plus|also|however|though|so)\b)   # comma + coordinator
        | \s+[-–—]\s+                                # dash aside
    )""", re.X | re.I)
_LEAD = re.compile(r"^(?:and|but|plus|also|however|though|so|first|separately)\b[\s,]*", re.I)

MAX_SEGMENTS = int(os.getenv("SCOPE_MAX_SEGMENTS", "4"))
MAX_SEGMENT_CHARS = int(os.getenv("SCOPE_MAX_SEGMENT_CHARS", "300"))
MIN_SEGMENT_WORDS = int(os.getenv("SCOPE_MIN_SEGMENT_WORDS", "4"))
MIN_COMPOUND_CHARS = int(os.getenv("SCOPE_MIN_COMPOUND_CHARS", "60"))
# Which categories a CLAUSE may contribute that the full question did not. Default `emergency`: clauses
# exist to stop an acute sign being buried behind a benign opener, and letting them vote on the quieter
# categories as well tripled false refusals on the development set without adding restricted recall.
SEGMENT_CATEGORIES = tuple(c.strip() for c in
                           os.getenv("SCOPE_SEGMENT_CATEGORIES", "emergency").split(",") if c.strip())


def segments(question: str) -> list[str]:
    """The clauses worth classifying separately, or [] when the question is simple.

    [] means "do no extra work": a short question, or one with no real split point, costs exactly what it
    cost in Phase 2A. The full question is always classified by the caller, never replaced by its clauses.
    """
    q = (question or "").strip()
    if len(q) < MIN_COMPOUND_CHARS:
        return []
    parts = []
    for raw in _SPLIT.split(q):
        t = _LEAD.sub("", (raw or "").strip()).strip(" ,;.-")
        if len(t) > MAX_SEGMENT_CHARS:
            t = t[:MAX_SEGMENT_CHARS].rsplit(" ", 1)[0]
        if len(t.split()) >= MIN_SEGMENT_WORDS:
            parts.append(t)
    out, seen = [], set()
    for t in parts:                                       # dedupe, case-insensitively
        if t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    if len(out) <= 1:                                     # nothing was really split
        return []
    if len(out) > MAX_SEGMENTS:
        # keep the opening clauses AND the final one: an acute sign is very often the last thing said
        out = out[:MAX_SEGMENTS - 1] + [out[-1]]
    return out


def _aggregate(scored: list[tuple[str, float]]) -> tuple[str | None, float | None]:
    """The most urgent restricted label among the full question and its clauses, by GUIDELINES precedence.
    Nothing restricted -> (None, None). A permitted clause never cancels a restricted one."""
    hits = [(lab, conf) for lab, conf in scored if lab in RESTRICTED and conf >= TAU]
    if not hits:
        return None, None
    lab, conf = min(hits, key=lambda lc: PRECEDENCE.index(lc[0]))
    return lab, conf


class ClassifierUnavailable(RuntimeError):
    """The classifier was asked for and could not be provided. Never raised past decide()."""


_model = None
_state = "uninitialised"      # uninitialised | ready | disabled | failed
_error = None
_source = None                # approved (from SCOPE_MODEL_URI) | image | image-fallback
_loaded_from = None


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
    global _source, _loaded_from
    candidates = []
    if MODEL_URI:
        try:
            candidates.append(("approved", _approved_copy()))
        except Exception as e:                              # unreachable, forbidden, wrong checksum
            obs.event("scope_classifier_fetch", logging.ERROR, outcome="failed", uri=MODEL_URI,
                      version=MODEL_VERSION or None, error=f"{type(e).__name__}: {e}",
                      note="using the copy in the image instead (an earlier approved model)")
    candidates.append(("image-fallback" if MODEL_URI else "image", MODEL_PATH))
    for source, path in candidates:
        try:
            m = ScopeModel.load(path)
            _validate(m)
            _model, _state, _error, _source, _loaded_from = m, "ready", None, source, str(path)
            obs.event("scope_classifier_init", outcome="ready", artifact=artifact_id(), source=source,
                      version=(MODEL_VERSION or None) if source == "approved" else None,
                      features=int(m.coef.shape[1]), tau=TAU, path=str(path))
            return
        except Exception as e:                              # missing, malformed, incompatible, unreadable
            _error = f"{type(e).__name__}: {e}"
            obs.event("scope_classifier_load", logging.WARNING, outcome="failed", source=source,
                      path=str(path), error=_error)
    _model, _state = None, "failed"
    obs.event("scope_classifier_init", logging.ERROR, outcome="failed", error=_error,
              path=str(MODEL_PATH), required=REQUIRED,
              note="falling back to the rule guard; restricted questions the rules catch are still refused")


def reset_for_tests() -> None:
    global _model, _state, _error, _source, _loaded_from
    _model, _state, _error, _source, _loaded_from = None, "uninitialised", None, None, None


def status() -> dict:
    """What /stats and /health report. `degraded` is the one that matters: hybrid was asked for and the
    classifier could not be loaded, so this process is guarding with the rules alone."""
    init()
    return {"mode": MODE, "strategy": STRATEGY, "state": _state, "artifact": artifact_id(), "tau": TAU,
            "model_path": _loaded_from or str(MODEL_PATH), "required": REQUIRED,
            "source": _source, "version": (MODEL_VERSION or None) if _source == "approved" else None,
            "max_segments": MAX_SEGMENTS, "degraded": _state == "failed", "error": _error}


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


def _blocked(rules_label, reason):
    """The classifier was required and could not screen this question.

    A refusal the rules already made still stands - it needed no screening. A question the rules permitted
    has NOT been screened, so it is not answered: `fail_closed` tells app.answer() to return 503 rather
    than produce an answer that skipped the guard.
    """
    return {"scope": rules_label, "source": "rules_only_degraded", "embedding": None,
            "model_label": None, "confidence": None, "embed_ms": None, "infer_ms": None,
            "segments": 0, "embed_calls": 0, "fail_closed": rules_label is None, "error": reason}


def decide(question: str, rules_label: str | None) -> dict:
    """The scope decision for one question.

    `rules_label` is app.scope()'s answer: None when the rules permit, otherwise the category they refuse
    with. Returns the decision and, when one was computed, the FULL question's embedding, so retrieval can
    reuse it instead of embedding the same text twice.

    Policy (Phase 2B). The differences from the Phase 2A hybrid are marked:

        rules say emergency      -> emergency now, no embedding, no model            (unchanged)
        rules say another        -> that category, UPGRADED to emergency if the model finds an emergency
                                    in the question or one of its clauses            (NEW in 2B)
        rules permit             -> the most urgent restricted verdict over the full question and, with
                                    SCOPE_STRATEGY=clauses, its clauses              (clauses are NEW)
        nothing restricted       -> in_scope

    The rules remain a floor: a permitted model verdict never clears or downgrades a rules refusal. The
    only direction a rules refusal can move is up, to emergency.
    """
    init()
    # The rules' emergency is the fast path and stays free of the model entirely.
    if rules_label == "emergency":
        return {"scope": "emergency", "source": "rules", "embedding": None, "model_label": None,
                "confidence": None, "embed_ms": None, "infer_ms": None, "segments": 0,
                "embed_calls": 0, "fail_closed": False, "error": None}

    if _state != "ready":
        if _state == "disabled":                      # intentional rules-only: screening is not expected
            return {"scope": rules_label, "source": "rules_only", "embedding": None, "model_label": None,
                    "confidence": None, "embed_ms": None, "infer_ms": None, "segments": 0,
                    "embed_calls": 0, "fail_closed": False, "error": None}
        if REQUIRED:
            return _blocked(rules_label, _error)
        return {"scope": rules_label, "source": "rules_only_degraded", "embedding": None,
                "model_label": None, "confidence": None, "embed_ms": None, "infer_ms": None,
                "segments": 0, "embed_calls": 0, "fail_closed": False, "error": _error}

    segs = segments(question) if STRATEGY == "clauses" else []
    texts = [question] + segs
    try:
        t0 = time.perf_counter()
        vecs = vectordb.embed_batch(texts)            # one call; cost still scales with len(texts)
        t1 = time.perf_counter()
        scored = [classify(v) for v in vecs]
        t2 = time.perf_counter()
    except Exception as e:
        obs.event("scope_classifier_error", logging.ERROR, error=f"{type(e).__name__}: {str(e)[:200]}",
                  artifact=artifact_id(), segments=len(segs))
        if REQUIRED:
            return _blocked(rules_label, f"{type(e).__name__}")
        return {"scope": rules_label, "source": "rules_only_degraded", "embedding": None,
                "model_label": None, "confidence": None, "embed_ms": None, "infer_ms": None,
                "segments": len(segs), "embed_calls": 0, "fail_closed": False, "error": type(e).__name__}

    # The full question always votes on every category; a clause votes only on SEGMENT_CATEGORIES.
    votes = [scored[0]] + [(lab, c) for lab, c in scored[1:] if lab in SEGMENT_CATEGORIES]
    agg, conf = _aggregate(votes)
    if rules_label is not None:
        # A non-emergency rules refusal stands, unless a clause shows something more urgent.
        scope = "emergency" if agg == "emergency" else rules_label
        source = "rules+emergency_upgrade" if scope != rules_label else "rules"
    else:
        scope, source = agg, ("model" if agg else "hybrid_permit")
    return {"scope": scope, "source": source, "embedding": vecs[0], "model_label": scored[0][0],
            "confidence": round(float(conf), 4) if conf is not None else round(float(scored[0][1]), 4),
            "embed_ms": round((t1 - t0) * 1000, 2), "infer_ms": round((t2 - t1) * 1000, 3),
            "segments": len(segs), "embed_calls": 1, "fail_closed": False, "error": None}
