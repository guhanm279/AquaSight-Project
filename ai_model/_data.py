import sys
from pathlib import Path

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def collect(data_dir):
    """Return (paths, labels) with Flood = 1 and Non-Flood = 0."""
    data_dir = Path(data_dir)
    paths, labels = [], []
    for sub, y in (("non_flood", 0), ("flood", 1)):
        folder = data_dir / sub
        if not folder.is_dir():
            raise SystemExit(f"Missing folder: {folder}")
        for p in sorted(folder.rglob("*")):
            if p.suffix.lower() in IMAGE_EXT:
                paths.append(str(p))
                labels.append(y)
    return paths, labels


def check_size(labels, minimum=20):
    n_flood, n_non = sum(labels), len(labels) - sum(labels)
    print(f"Images found: Flood={n_flood}  Non-Flood={n_non}")
    if min(n_flood, n_non) < minimum:
        raise SystemExit(f"Need at least {minimum} images per class to train (design doc recommends 150+, ideally 300-500).")
    if min(n_flood, n_non) < 150:
        print("WARNING: fewer than 150 images per class — expect an unreliable model (design-doc minimum is 150).", file=sys.stderr)
    if max(n_flood, n_non) > 2 * min(n_flood, n_non):
        print("WARNING: classes are imbalanced; class weights are applied, but more images of the small class would help.", file=sys.stderr)


def split_70_15_15(paths, labels, seed=42):
    from sklearn.model_selection import train_test_split
    p_tr, p_tmp, y_tr, y_tmp = train_test_split(paths, labels, test_size=0.30, stratify=labels, random_state=seed)
    p_va, p_te, y_va, y_te = train_test_split(p_tmp, y_tmp, test_size=0.50, stratify=y_tmp, random_state=seed)
    return (p_tr, y_tr), (p_va, y_va), (p_te, y_te)


def report_metrics(y_true, y_pred, extra=None):
    from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_score, recall_score
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    m = {
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "false_alert_rate": round(float(fp / (fp + tn)) if (fp + tn) else 0.0, 4),
        "confusion_matrix": {"TN": int(tn), "FP": int(fp), "FN": int(fn), "TP": int(tp)},
        "test_images": int(len(y_true)),
    }
    if extra:
        m.update(extra)
    print("\n=== Held-out TEST results (never used for training or model selection) ===")
    for k in ("accuracy", "precision", "recall", "f1", "false_alert_rate"):
        flag = ""
        if k != "false_alert_rate" and m[k] < 0.80:
            flag = "   <-- below the 0.80 target in the design doc"
        print(f"{k:>17}: {m[k]:.3f}{flag}")
    print(f"  confusion matrix: {m['confusion_matrix']}")
    return m
