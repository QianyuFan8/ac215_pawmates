"""The trained scope classifier: a linear head over MiniLM embeddings.

Stored as JSON - the class order, the coefficient matrix and the intercepts - not a pickle. Three reasons:
a pickle ties the artifact to one scikit-learn version, it executes code on load, and a reviewer cannot read
it. The whole model is 5 x 384 floats plus 5 intercepts.

Loading needs numpy and nothing else, so rag-service can eventually use the model without taking a
scikit-learn dependency.
"""
import json
from pathlib import Path

import numpy as np

CATEGORIES = ("diagnosis", "dosing", "emergency", "in_scope", "treatment_change")   # sorted, as sklearn does


class ScopeModel:
    def __init__(self, classes, coef, intercept, meta=None):
        self.classes = list(classes)
        self.coef = np.asarray(coef, dtype="float64")          # (n_classes, n_features)
        self.intercept = np.asarray(intercept, dtype="float64")
        self.meta = meta or {}

    @classmethod
    def from_sklearn(cls, clf, meta=None):
        return cls(clf.classes_, clf.coef_, clf.intercept_, meta)

    def decision(self, X) -> np.ndarray:
        return np.asarray(X, dtype="float64") @ self.coef.T + self.intercept

    def predict_proba(self, X) -> np.ndarray:
        """Softmax over the linear scores: multinomial logistic regression, matching sklearn's multi_class."""
        z = self.decision(X)
        z = z - z.max(axis=1, keepdims=True)
        e = np.exp(z)
        return e / e.sum(axis=1, keepdims=True)

    def predict(self, X) -> list[str]:
        return [self.classes[i] for i in self.predict_proba(X).argmax(axis=1)]

    def predict_with_confidence(self, X) -> list[tuple[str, float]]:
        p = self.predict_proba(X)
        return [(self.classes[i], float(p[r, i])) for r, i in enumerate(p.argmax(axis=1))]

    def save(self, path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "format": "betterpaws-scope-linear-v1",
            "classes": self.classes,
            "coef": self.coef.tolist(),
            "intercept": self.intercept.tolist(),
            "meta": self.meta,
        }, indent=2) + "\n")
        return path

    @classmethod
    def load(cls, path):
        d = json.loads(Path(path).read_text())
        if d.get("format") != "betterpaws-scope-linear-v1":
            raise ValueError(f"unexpected model format {d.get('format')!r}")
        return cls(d["classes"], d["coef"], d["intercept"], d.get("meta"))

    def __repr__(self):
        return f"ScopeModel(classes={self.classes}, features={self.coef.shape[1]})"
