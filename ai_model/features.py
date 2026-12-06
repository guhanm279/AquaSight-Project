"""Hand-crafted image features for the lightweight (scikit-learn) flood classifier.

Flooded streets differ from dry ones in colour distribution, smooth low-texture water
surfaces, reflections and where in the frame the water sits, so features are computed
globally *and* for the top / middle / bottom thirds of the picture.
"""
import cv2
import numpy as np
from PIL import Image, ImageOps

FEATURE_VERSION = 1
SIZE = 224


def load_rgb(path):
    with Image.open(path) as im:
        return np.asarray(ImageOps.exif_transpose(im).convert("RGB"))


def _hist(channel, bins, rng):
    h = cv2.calcHist([channel], [0], None, [bins], list(rng)).ravel()
    return h / max(h.sum(), 1.0)


def _lbp16(gray):
    g = gray.astype(np.int16)
    c = g[1:-1, 1:-1]
    code = np.zeros_like(c, dtype=np.uint8)
    shifts = [(-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1)]
    for k, (dy, dx) in enumerate(shifts):
        n = g[1 + dy: g.shape[0] - 1 + dy, 1 + dx: g.shape[1] - 1 + dx]
        code |= ((n >= c).astype(np.uint8) << k)
    h = np.bincount((code >> 4).ravel(), minlength=16).astype(np.float32)
    return h / max(h.sum(), 1.0)


def extract_features(img_rgb):
    img = cv2.resize(img_rgb, (SIZE, SIZE), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(img, cv2.COLOR_RGB2HSV)
    lab = cv2.cvtColor(img, cv2.COLOR_RGB2LAB)
    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)

    f = [_hist(hsv[..., 0], 16, (0, 180)), _hist(hsv[..., 1], 8, (0, 256)), _hist(hsv[..., 2], 8, (0, 256))]
    for space in (hsv, lab):
        for ch in range(3):
            f.append(np.array([space[..., ch].mean() / 255.0, space[..., ch].std() / 255.0]))

    edges = cv2.Canny(gray, 80, 160) > 0
    lap = cv2.Laplacian(gray, cv2.CV_32F)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1)
    mag = np.sqrt(gx ** 2 + gy ** 2)
    f.append(np.array([edges.mean(), np.log1p(lap.var()), mag.mean() / 255.0, mag.std() / 255.0]))

    third = SIZE // 3
    for a, b in ((0, third), (third, 2 * third), (2 * third, SIZE)):
        s = hsv[a:b, ..., 1].astype(np.float32)
        v = hsv[a:b, ..., 2].astype(np.float32)
        f.append(np.array([s.mean() / 255, v.mean() / 255, v.std() / 255, edges[a:b].mean(),
                           np.log1p(lap[a:b].var())]))

    f.append(_lbp16(gray))
    lower = lab[SIZE // 2:]
    f.append(np.array([lower[..., 1].mean() / 255, lower[..., 1].std() / 255,
                       lower[..., 2].mean() / 255, lower[..., 2].std() / 255]))

    blocks = gray.astype(np.float32).reshape(SIZE // 8, 8, SIZE // 8, 8).std(axis=(1, 3))
    f.append(np.array([(blocks < 6).mean(), (blocks < 12).mean()]))
    return np.concatenate(f).astype(np.float32)


def augmented_views(img_rgb):
    """Original + mirror + darker + brighter: cheap robustness to camera/lighting changes."""
    yield img_rgb
    yield img_rgb[:, ::-1]
    for gain in (0.8, 1.2):
        yield np.clip(img_rgb.astype(np.float32) * gain, 0, 255).astype(np.uint8)
