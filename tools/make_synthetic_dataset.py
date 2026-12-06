"""Generate SYNTHETIC cartoon 'street' images to smoke-test the training pipeline.

   !! These are NOT real flood photos. A model trained on them proves the code runs,
   !! nothing about real-world accuracy. Never copy them into dataset/ for your real model.

   python tools/make_synthetic_dataset.py --out dataset_synthetic --per-class 120
"""
import argparse
import random
from pathlib import Path

import numpy as np
from PIL import Image


def scene(flood, rnd, size=(256, 256)):
    w, h = size
    img = np.zeros((h, w, 3), np.float32)
    horizon = int(h * rnd.uniform(0.30, 0.42))
    sky = np.array([rnd.randint(120, 200), rnd.randint(160, 215), rnd.randint(200, 245)], np.float32)
    img[:horizon] = sky
    for _ in range(rnd.randint(3, 8)):                       # buildings / trees
        x, bw = rnd.randint(0, w - 30), rnd.randint(20, 60)
        bh = rnd.randint(25, horizon)
        img[horizon - bh: horizon, x: x + bw] = [rnd.randint(50, 130)] * 3
    if flood:
        base = np.array([rnd.randint(85, 130), rnd.randint(100, 135), rnd.randint(100, 135)], np.float32)
        img[horizon:] = base
        for y in range(horizon, h):                          # smooth surface + ripples
            img[y] += 14 * np.sin(y / rnd.uniform(2.5, 5))
        for x0 in range(0, w, 1):                            # mirrored reflection of the skyline
            pass
        refl = img[max(0, horizon - (h - horizon)): horizon][::-1]
        n = min(len(refl), h - horizon)
        img[horizon: horizon + n] = 0.55 * img[horizon: horizon + n] + 0.45 * refl[:n]
        for _ in range(rnd.randint(0, 2)):                   # vehicle roof poking out
            x = rnd.randint(10, w - 70)
            img[horizon + 30: horizon + 55, x: x + 60] = [rnd.randint(40, 200)] * 3
        noise = 4
    else:
        base = rnd.randint(70, 115)
        img[horizon:] = base
        for y in range(horizon, h):
            img[y] += rnd.uniform(-3, 3)
        for x in range(0, w, 40):                            # lane markings
            img[int(h * 0.75): int(h * 0.78), x: x + 22] = 225
        img[horizon: horizon + 8] = [150, 150, 150]          # kerb
        if rnd.random() < 0.3:                               # wet-but-dry-enough road
            img[horizon:] *= 0.8
        noise = 22                                           # gritty asphalt texture
    img += np.random.default_rng(rnd.randint(0, 10**6)).normal(0, noise, img.shape)
    img *= rnd.uniform(0.75, 1.15)
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="dataset_synthetic")
    ap.add_argument("--per-class", type=int, default=120)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    rnd = random.Random(a.seed)
    for name, flood in (("flood", True), ("non_flood", False)):
        d = Path(a.out) / name
        d.mkdir(parents=True, exist_ok=True)
        for i in range(a.per_class):
            scene(flood, rnd).save(d / f"{name}_{i:04d}.jpg", quality=90)
    print(f"Wrote {a.per_class} synthetic images per class to {a.out}/  (pipeline test only)")


if __name__ == "__main__":
    main()
