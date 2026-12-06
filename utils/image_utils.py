"""Safe handling of uploaded photos: validate, normalise, strip EXIF (privacy), fingerprint."""
import base64
import io
import uuid
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

import config

MAX_SIDE = 1600
Image.MAX_IMAGE_PIXELS = 60_000_000  # guards against decompression bombs


class ImageError(ValueError):
    pass


def dhash(img, size=8):
    """64-bit difference hash as 16 hex chars. Near-identical photos have a tiny Hamming distance."""
    g = np.asarray(img.convert("L").resize((size + 1, size), Image.LANCZOS), dtype=np.int16)
    bits = 0
    for flag in (g[:, :-1] > g[:, 1:]).ravel():
        bits = (bits << 1) | int(flag)
    return f"{bits:016x}"


def hamming(a, b):
    try:
        return bin(int(a, 16) ^ int(b, 16)).count("1")
    except (TypeError, ValueError):
        return 64


def save_upload(data, dest_dir=None):
    """Validate + normalise an upload. Returns (relative_path, dhash_hex, saved_path)."""
    if not data:
        raise ImageError("The uploaded file is empty.")
    if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise ImageError(f"Photo is larger than {config.MAX_UPLOAD_MB} MB. Please upload a smaller image.")
    try:
        probe = Image.open(io.BytesIO(data))
        probe.verify()
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img).convert("RGB")
    except Exception:
        raise ImageError("That file isn't a readable JPG/PNG photo.")
    if min(img.size) < 64:
        raise ImageError("The photo is too small to analyse. Please upload a clearer image.")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    dest_dir = Path(dest_dir or config.UPLOAD_DIR)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"report_{uuid.uuid4().hex[:12]}.jpg"
    img.save(dest, "JPEG", quality=88, optimize=True)  # re-encoding drops EXIF/GPS from the stored copy
    try:
        rel = str(dest.relative_to(config.ROOT)).replace("\\", "/")
    except ValueError:
        rel = str(dest)
    return rel, dhash(img), dest


def resolve(photo_path):
    p = Path(photo_path or "")
    return p if p.is_absolute() else config.ROOT / p


def remove_photo(photo_path):
    try:
        p = resolve(photo_path)
        if p.is_file() and config.UPLOAD_DIR.resolve() in p.resolve().parents:
            p.unlink()
    except OSError:
        pass


def thumbnail_b64(photo_path, size=280):
    """Small base64 JPEG for map popups; '' if the file is missing."""
    try:
        with Image.open(resolve(photo_path)) as im:
            im = im.convert("RGB")
            im.thumbnail((size, size))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=70)
        return base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return ""
