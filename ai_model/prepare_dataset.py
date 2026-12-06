"""Audit the dataset before training: corrupt files, duplicates, class balance, resolution.
Writes dataset/dataset_info.csv (keeps any 'source'/'notes' you typed in earlier).

    python ai_model/prepare_dataset.py
    python ai_model/prepare_dataset.py --quarantine-duplicates
"""
import argparse
import csv
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image  # noqa: E402

import config  # noqa: E402
from ai_model._data import IMAGE_EXT  # noqa: E402
from utils.image_utils import dhash, hamming  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(config.DATASET_DIR))
    ap.add_argument("--quarantine-duplicates", action="store_true", help="move duplicates to dataset/_duplicates")
    args = ap.parse_args(argv)
    root = Path(args.data)
    info_path = root / "dataset_info.csv"
    old = {}
    if info_path.exists():
        with open(info_path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                old[(row.get("label"), row.get("image_name"))] = row

    rows, hashes, bad = [], [], []
    for label in ("flood", "non_flood"):
        folder = root / label
        for p in sorted(folder.rglob("*")) if folder.is_dir() else []:
            if p.suffix.lower() not in IMAGE_EXT:
                continue
            try:
                with Image.open(p) as im:
                    im = im.convert("RGB")
                    w, h = im.size
                    hv = dhash(im)
            except Exception:
                bad.append(p)
                continue
            prev = old.get((label, p.name), {})
            rows.append({"image_name": p.name, "label": label, "source": prev.get("source", ""),
                         "notes": prev.get("notes", ""), "width": w, "height": h, "dhash": hv, "_path": p})
            hashes.append(hv)

    dups, conflicts = [], []
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            if hamming(rows[i]["dhash"], rows[j]["dhash"]) <= 2:
                (conflicts if rows[i]["label"] != rows[j]["label"] else dups).append((rows[i], rows[j]))

    n = {k: sum(1 for r in rows if r["label"] == k) for k in ("flood", "non_flood")}
    print(f"Readable images: flood={n['flood']}  non_flood={n['non_flood']}   unreadable={len(bad)}")
    for p in bad:
        print("  corrupt:", p)
    small = [r for r in rows if min(r["width"], r["height"]) < 224]
    print(f"Images smaller than 224px on a side: {len(small)}")
    print(f"Near-duplicate pairs (same class): {len(dups)}   |   same photo labelled BOTH classes: {len(conflicts)}")
    for a, b in conflicts:
        print(f"  CONFLICT -> {a['label']}/{a['image_name']}  vs  {b['label']}/{b['image_name']}")
    print("Duplicates leak between train/test splits and inflate accuracy — remove them.")

    if args.quarantine_duplicates and dups:
        qdir = root / "_duplicates"
        qdir.mkdir(exist_ok=True)
        moved = set()
        for _, b in dups:
            if b["_path"] in moved or not b["_path"].exists():
                continue
            shutil.move(str(b["_path"]), str(qdir / f"{b['label']}__{b['image_name']}"))
            moved.add(b["_path"])
        rows = [r for r in rows if r["_path"] not in moved]
        print(f"Moved {len(moved)} duplicate images to {qdir}")

    with open(info_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["image_name", "label", "source", "notes", "width", "height", "dhash"],
                           extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"Wrote {info_path}")
    if min(n.values()) < 150:
        print("Reminder: the design doc recommends at least 150 images per class (300-500 is better).")


if __name__ == "__main__":
    main()
