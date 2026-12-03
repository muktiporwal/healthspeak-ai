"""Load the locally trained models and run inference. No network; nothing here raises into a request.

A joblib file is a pickle, so loading one runs code. Only files listed in `manifest.json` with a matching
SHA-256 are opened. That catches a damaged or half-copied file; it does NOT protect against someone who can
write to the folder (they can rewrite the manifest too), so keep it as protected as the source code.
"""

import hashlib
import json
import logging
import threading
from dataclasses import dataclass
from pathlib import Path

from app.core.config import get_settings
from app.ml.features import FEATURE_VERSION, model_input

log = logging.getLogger("healthspeak.ml")

NAMES = ("department", "priority")
DEFAULT_DIR = Path(__file__).parent / "artifacts"


@dataclass
class Loaded:
    name: str
    state: str  # ready | unavailable | disabled
    detail: str | None = None
    pipeline: object = None
    threshold: float = 1.0
    info: dict | None = None  # provenance from the manifest


_cache: dict[str, Loaded] = {}
_lock = threading.Lock()


def artifacts_dir() -> Path:
    return Path(get_settings().ml_artifacts_dir or DEFAULT_DIR)


def reset() -> None:
    """Forget loaded models (after retraining, and in tests)."""
    with _lock:
        _cache.clear()


def _load(name: str) -> Loaded:
    folder = artifacts_dir()
    try:
        import sklearn

        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        entry = manifest["models"][name]
        if manifest["sklearn"] != sklearn.__version__:
            return Loaded(name, "unavailable", "Trained with another scikit-learn version: retrain.")
        if manifest["feature_version"] != FEATURE_VERSION:
            return Loaded(name, "unavailable", "Trained with other text preparation: retrain.")
        path = folder / f"{name}.joblib"
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            return Loaded(name, "unavailable", "Model file does not match its manifest: retrain.")
        import joblib

        sources = manifest["data"]["label_sources"]
        info = {"algorithm": "TF-IDF + Logistic Regression", "trained_at": manifest["created_at"],
                "training_rows": manifest["data"]["rows"], "label_sources": sources,
                "synthetic": "synthetic" in sources}
        return Loaded(name, "ready", None, joblib.load(path), float(entry["threshold"]), info)
    except FileNotFoundError:
        return Loaded(name, "unavailable", "Not trained yet: run `python -m app.ml.train`.")
    except Exception as exc:  # noqa: BLE001 - any damage means "use the rules"
        log.error("Could not load the %s model (%s)", name, type(exc).__name__)
        return Loaded(name, "unavailable", f"Could not be loaded ({type(exc).__name__}).")


def get(name: str) -> Loaded:
    if not get_settings().ml_enabled:
        return Loaded(name, "disabled", "ML_ENABLED is false.")
    with _lock:
        if name not in _cache:
            _cache[name] = _load(name)
        return _cache[name]


def _unsupported_script(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(c.isascii() for c in letters) / len(letters) < 0.8


def _coverage(pipeline, text: str) -> float:
    """Share of the words in `text` that the model saw in training."""
    words = pipeline.named_steps["tfidf"].transformer_list[0][1]
    analyse = words.build_analyzer()
    unigrams = [w for w in analyse(text) if " " not in w and not w.startswith("symptom_")]
    return sum(w in words.vocabulary_ for w in unigrams) / len(unigrams) if unigrams else 0.0


def predict(name: str, english_text: str) -> dict:
    """{"status": "ok", "classes": [(label, probability), ...best first], ...} or a status saying why not:
    unavailable | disabled | no_input | unsupported_language | error."""
    try:
        loaded = get(name)
        if loaded.state != "ready":
            return {"status": loaded.state, "detail": loaded.detail}
        if _unsupported_script(english_text):
            return {"status": "unsupported_language", "detail": "The text is not English."}
        prepared = model_input(english_text)
        if not prepared:
            return {"status": "no_input", "detail": "No current complaint of the patient's own was found."}
        coverage = _coverage(loaded.pipeline, prepared)
        proba = loaded.pipeline.predict_proba([prepared])[0]
        ranked = sorted(zip(loaded.pipeline.classes_, proba), key=lambda p: -p[1])
        familiar = coverage >= 0.5
        return {"status": "ok", "classes": [(str(c), round(float(p), 3)) for c, p in ranked],
                "threshold": loaded.threshold, "familiar_words": round(coverage, 2),
                "confident": bool(familiar and ranked[0][1] >= loaded.threshold), "model": loaded.info}
    except Exception as exc:  # noqa: BLE001
        log.error("The %s model failed (%s)", name, type(exc).__name__)  # no patient text in the log
        return {"status": "error", "detail": "The model failed on this text."}
