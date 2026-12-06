"""One entry point for photo verification.

Backends, in order of preference (override with AQUASIGHT_BACKEND=keras|lite|none):
  1. keras  - MobileNetV2 transfer-learning model   (ai_model/model/aquasight_flood_model.keras)
  2. lite   - scikit-learn model on OpenCV features  (ai_model/model/aquasight_lite_model.joblib)
  3. none   - no model yet: every report goes to "Needs Review" instead of faking a prediction
"""
import json
import os
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

import config

INPUT_SIZE = (224, 224)


@dataclass
class Prediction:
    label: str            # "Flood" | "Non-Flood" | "Unknown"
    confidence: float     # confidence in `label`, 0-1
    flood_probability: float
    backend: str          # "keras" | "lite" | "none"
    message: str = ""


# ------------------------------------------------------------------ backend discovery
def _keras_path():
    return next((p for p in config.KERAS_MODEL_PATHS if p.exists()), None)


def _tf_available():
    try:
        import tensorflow  # noqa: F401
        return True
    except Exception:
        return False


def choose_backend():
    pref = os.getenv("AQUASIGHT_BACKEND", "auto").lower()
    if pref == "none":
        return "none"
    if pref in ("auto", "keras") and _keras_path() and _tf_available():
        return "keras"
    if pref in ("auto", "lite") and config.LITE_MODEL_PATH.exists():
        return "lite"
    return "none"


def _positive_label():
    """Which class does the model's single sigmoid output represent?

    New models are trained with Flood = 1, so the output is P(Flood).
    Legacy labels.json lists were ordered [class0, class1] and a sigmoid is P(class1).
    v1 ignored this and treated P(Non-Flood) as P(Flood), inverting every prediction.
    """
    try:
        data = json.loads(config.LABELS_PATH.read_text())
    except Exception:
        return "Flood"
    if isinstance(data, dict):
        return data.get("positive_class", "Flood")
    if isinstance(data, list) and len(data) == 2:
        return data[1]
    return "Flood"


@lru_cache(maxsize=2)
def _load_keras(path, mtime):
    import tensorflow as tf
    return tf.keras.models.load_model(path, compile=False)


@lru_cache(maxsize=2)
def _load_lite(path, mtime):
    import joblib
    return joblib.load(path)


# ------------------------------------------------------------------ prediction
def _from_probability(p_flood, backend):
    p_flood = float(min(max(p_flood, 0.0), 1.0))
    label = "Flood" if p_flood >= 0.5 else "Non-Flood"
    conf = p_flood if label == "Flood" else 1.0 - p_flood
    return Prediction(label, conf, p_flood, backend)


def predict(image_path):
    backend = choose_backend()
    try:
        if backend == "keras":
            from PIL import Image, ImageOps
            path = _keras_path()
            model = _load_keras(str(path), path.stat().st_mtime)
            with Image.open(image_path) as im:
                im = ImageOps.exif_transpose(im).convert("RGB").resize(INPUT_SIZE)
            x = np.expand_dims(np.asarray(im, dtype="float32"), 0)  # 0-255: scaling is inside the model
            p = float(np.ravel(model.predict(x, verbose=0))[0])
            if _positive_label().lower().replace("-", "").replace("_", "") != "flood":
                p = 1.0 - p
            return _from_probability(p, "keras")
        if backend == "lite":
            from ai_model.features import extract_features, load_rgb
            bundle = _load_lite(str(config.LITE_MODEL_PATH), config.LITE_MODEL_PATH.stat().st_mtime)
            model = bundle["model"]
            proba = model.predict_proba(extract_features(load_rgb(image_path))[None, :])[0]
            p = float(proba[list(model.classes_).index(1)])  # class 1 == Flood
            return _from_probability(p, "lite")
    except Exception as exc:  # a broken model must never crash the reporting flow
        return Prediction("Unknown", 0.0, 0.0, "none", f"Model error ({type(exc).__name__}); routed to manual review.")
    return Prediction("Unknown", 0.0, 0.0, "none",
                      "No trained model found. Train one (see README) — reports go to manual review meanwhile.")


def predict_image(image_path):
    """Backward-compatible helper: (label, confidence, message)."""
    p = predict(image_path)
    return p.label, p.confidence, p.message


def get_model_status():
    backend = choose_backend()
    metrics = {}
    mfile = config.MODEL_DIR / f"metrics_{backend}.json"
    if backend != "none" and mfile.exists():
        try:
            metrics = json.loads(mfile.read_text())
        except Exception:
            pass
    names = {"keras": "MobileNetV2 (TensorFlow/Keras)", "lite": "Lightweight OpenCV + scikit-learn model",
             "none": "No trained model yet"}
    return {"backend": backend, "name": names[backend], "ready": backend != "none", "metrics": metrics}


if __name__ == "__main__":
    import sys
    if len(sys.argv) != 2:
        raise SystemExit("usage: python ai_model/classifier.py <image>")
    print(predict(sys.argv[1]))
