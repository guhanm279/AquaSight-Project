"""Train the lightweight classifier. Runs on any laptop CPU in about a minute — no GPU, no internet.

    python ai_model/train_lite.py                 # uses dataset/flood and dataset/non_flood
    python ai_model/train_lite.py --data my_data
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import joblib  # noqa: E402
import numpy as np  # noqa: E402
from sklearn.calibration import CalibratedClassifierCV  # noqa: E402
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import f1_score  # noqa: E402
from sklearn.pipeline import make_pipeline  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402

import config  # noqa: E402
from ai_model._data import check_size, collect, report_metrics, split_70_15_15  # noqa: E402
from ai_model.features import FEATURE_VERSION, augmented_views, extract_features, load_rgb  # noqa: E402


def featurise(paths, labels, augment):
    X, y, kept = [], [], 0
    for p, lab in zip(paths, labels):
        try:
            img = load_rgb(p)
        except Exception as exc:
            print(f"skip unreadable image {p}: {exc}", file=sys.stderr)
            continue
        views = augmented_views(img) if augment else [img]
        for v in views:
            X.append(extract_features(np.ascontiguousarray(v)))
            y.append(lab)
        kept += 1
    return np.array(X), np.array(y), kept


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(config.DATASET_DIR))
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--no-augment", action="store_true")
    ap.add_argument("--min-per-class", type=int, default=20)
    args = ap.parse_args(argv)

    paths, labels = collect(args.data)
    check_size(labels, args.min_per_class)
    (p_tr, y_tr), (p_va, y_va), (p_te, y_te) = split_70_15_15(paths, labels, args.seed)
    print(f"Split 70/15/15 -> train {len(p_tr)}, validation {len(p_va)}, test {len(p_te)}")

    print("Extracting features…")
    Xtr, ytr, _ = featurise(p_tr, y_tr, augment=not args.no_augment)
    Xva, yva, _ = featurise(p_va, y_va, augment=False)
    Xte, yte, _ = featurise(p_te, y_te, augment=False)

    candidates = {
        "logistic_regression": make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=3000, class_weight="balanced")),
        "random_forest": RandomForestClassifier(n_estimators=300, min_samples_leaf=2, class_weight="balanced_subsample",
                                                n_jobs=-1, random_state=args.seed),
        "hist_gradient_boosting": HistGradientBoostingClassifier(max_depth=4, learning_rate=0.08, max_iter=200,
                                                                 random_state=args.seed),
    }
    scores = {}
    for name, est in candidates.items():
        est.fit(Xtr, ytr)
        scores[name] = f1_score(yva, est.predict(Xva))
        print(f"  validation F1  {name:<24} {scores[name]:.3f}")
    best = max(scores, key=scores.get)
    print(f"Selected: {best}")

    # Final model: probability-calibrated so "70% confidence" actually means ~70%.
    # Fit on train+validation; the test split stays untouched for an honest score.
    X_fit = np.vstack([Xtr, Xva])
    y_fit = np.concatenate([ytr, yva])
    final = CalibratedClassifierCV(candidates[best], method="sigmoid", cv=5)
    final.fit(X_fit, y_fit)

    p_flood = final.predict_proba(Xte)[:, list(final.classes_).index(1)]
    metrics = report_metrics(yte, (p_flood >= 0.5).astype(int), {
        "backend": "lite", "algorithm": best, "train_images": len(p_tr), "validation_images": len(p_va),
        "validation_f1": {k: round(float(v), 4) for k, v in scores.items()},
    })

    config.MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": final, "feature_version": FEATURE_VERSION, "classes": {"0": "Non-Flood", "1": "Flood"},
                 "algorithm": best}, config.LITE_MODEL_PATH)
    (config.MODEL_DIR / "metrics_lite.json").write_text(json.dumps(metrics, indent=2))
    print(f"\nSaved model   -> {config.LITE_MODEL_PATH}")
    print(f"Saved metrics -> {config.MODEL_DIR / 'metrics_lite.json'}")


if __name__ == "__main__":
    main()
