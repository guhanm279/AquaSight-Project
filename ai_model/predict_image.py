"""CLI: python ai_model/predict_image.py path/to/photo.jpg"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ai_model.classifier import predict, predict_image  # noqa: E402,F401

if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python ai_model/predict_image.py <image>")
    p = predict(sys.argv[1])
    print(f"backend={p.backend}  label={p.label}  confidence={p.confidence:.1%}  P(flood)={p.flood_probability:.3f}")
    if p.message:
        print(p.message)
