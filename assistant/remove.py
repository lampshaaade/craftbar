"""Object removal helpers (pure numpy/PIL): where to point SAM inside a rough selection, which pixels to
erase, and matching the film grain of a filled area to its surroundings."""
from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageFilter


def _grow(b: np.ndarray, r: int) -> np.ndarray:
    if r <= 0:
        return b
    return np.asarray(Image.fromarray((b * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(2 * r + 1))) > 127


def prompt_points(sel: np.ndarray, n_neg: int = 8):
    """SAM prompts for a rough selection: the object is in the middle (positive point), the rim of the
    selection is background (negative points). A box prompt picks the plain surface around a small
    object instead (seen on a ceiling speaker), points do not."""
    ys, xs = np.nonzero(sel)
    cy, cx = ys.mean(), xs.mean()
    if not sel[int(round(cy)), int(round(cx))]:  # centroid outside (crescent shape): nearest inside pixel
        i = np.argmin((ys - cy) ** 2 + (xs - cx) ** 2)
        cy, cx = ys[i], xs[i]
    pos = [{"x": int(round(cx)), "y": int(round(cy))}]
    span = max(xs.max() - xs.min(), ys.max() - ys.min())
    back = max(3, int(0.04 * span))
    h, w = sel.shape
    neg = []
    for k in range(n_neg):
        a = 2 * math.pi * k / n_neg
        dx, dy = math.cos(a), math.sin(a)
        far = None
        for t in range(1, 2 * span):
            x, y = int(round(cx + dx * t)), int(round(cy + dy * t))
            if not (0 <= x < w and 0 <= y < h):
                break
            if sel[y, x]:
                far = t
        if far is None or far <= back:
            continue
        t = far - back
        x, y = int(round(cx + dx * t)), int(round(cy + dy * t))
        if sel[y, x]:
            neg.append({"x": x, "y": y})
    return pos, neg


def erase_mask(sel: np.ndarray, obj: np.ndarray | None, min_frac: float = 0.03, max_frac: float = 0.85):
    """(pixels to erase, 'objet' | 'sélection'). The object SAM found, with a margin, when it is credible
    (a real part of the selection, not the surface around it); otherwise the whole selection."""
    area = max(int(sel.sum()), 1)
    if obj is None:
        return sel.copy(), "sélection"
    o = obj & _grow(sel, 2)
    frac = o.sum() / area
    if not (min_frac <= frac <= max_frac):
        return sel.copy(), "sélection"
    r_eq = math.sqrt(o.sum() / math.pi)
    d = max(6, round(0.15 * r_eq))
    return _grow(o, d) & _grow(sel, d), "objet"


def _highpass(a: np.ndarray) -> np.ndarray:
    g = np.asarray(a, dtype=np.float64)
    g = g @ np.array([0.299, 0.587, 0.114]) if g.ndim == 3 else g
    blur = np.asarray(Image.fromarray(np.clip(g, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(2)),
                      dtype=np.float64)
    return g - blur


def grain_match(filled: np.ndarray, orig: np.ndarray, mask: np.ndarray, seed: int = 0) -> np.ndarray:
    """Add fine noise to the filled pixels so their grain matches the untouched surroundings (a fill
    computed at a reduced size, or by a model that smooths, shows as a flat patch otherwise)."""
    ring = _grow(mask, 25) & ~mask
    if ring.sum() < 50:
        ring = ~mask
    target = _highpass(orig)[ring].std()
    current = _highpass(filled)[mask].std()
    out = np.asarray(filled).copy()
    if not mask.any() or current >= target:
        return out
    rng = np.random.default_rng(seed)
    noise = rng.normal(0, 1, mask.shape)
    nb = np.asarray(Image.fromarray(np.clip(noise * 40 + 128, 0, 255).astype(np.uint8)).filter(
        ImageFilter.GaussianBlur(2)), dtype=np.float64)
    hp_noise = (noise * 40 + 128) - nb
    hp_noise /= max(hp_noise.std(), 1e-6)
    add = hp_noise * math.sqrt(target ** 2 - current ** 2)
    res = out.astype(np.float64)
    res[mask] += add[mask][:, None] if res.ndim == 3 else add[mask]
    out = np.clip(np.round(res), 0, 255).astype(np.uint8)
    out[~mask] = np.asarray(filled)[~mask]
    return out


def choose_erase(sel: np.ndarray, candidates):
    """First credible SAM result in priority order (centre point alone, then centre + rim points);
    the whole selection when none is."""
    for obj in candidates:
        m, used = erase_mask(sel, obj)
        if used == "objet":
            return m, used
    return sel.copy(), "sélection"


def shadow_region(img: np.ndarray, fill: np.ndarray, sel: np.ndarray, obj: np.ndarray,
                  ratio: float = 0.88) -> np.ndarray:
    """Pixels of the selection, near the object, clearly darker than the surface would be without it
    (`fill`: a first removal of the whole selection). Photoshop's Remove takes cast shadows along."""
    lum = lambda a: np.asarray(a, dtype=np.float64)[..., :3] @ np.array([0.299, 0.587, 0.114])  # noqa: E731
    darker = lum(img) < ratio * np.maximum(lum(fill), 1.0)
    reach = max(8, round(0.6 * math.sqrt(obj.sum() / math.pi)))
    return darker & sel & ~obj & _grow(obj, reach)


def tone_match(filled: np.ndarray, orig: np.ndarray, mask: np.ndarray, ring: int = 12) -> np.ndarray:
    """Remove a low-frequency tint step between a fill and its surroundings: the colour difference
    measured in a ring just outside the mask is diffused smoothly inside it (a cheap seamless clone)."""
    if not mask.any():
        return np.asarray(filled).copy()
    f, o = np.asarray(filled, np.float64), np.asarray(orig, np.float64)
    near = _grow(mask, ring) & ~mask
    if near.sum() < 20:
        return np.asarray(filled).copy()
    # the fill continues past the mask in the crop it came from? no: estimate what the fill would be in
    # the ring from the fill's own edge, by blurring the fill outwards
    span = max(8, int(np.sqrt(mask.sum() / np.pi)))
    w_in = mask.astype(np.float64)
    from .matte import box
    f_ext = box(f * w_in[..., None], ring) / np.maximum(box(w_in, ring), 1e-6)[..., None]
    diff = np.where(near[..., None], o - f_ext, 0.0)
    w = near.astype(np.float64)
    corr = box(diff, span) / np.maximum(box(w, span), 1e-6)[..., None]
    for _ in range(3):  # widen where the ring is far (centre of big masks)
        hole = box(w, span) < 1e-4
        if not hole.any():
            break
        span *= 2
        c2 = box(diff, span) / np.maximum(box(w, span), 1e-6)[..., None]
        corr[hole] = c2[hole]
    out = f.copy()
    out[mask] += corr[mask]
    out = np.clip(np.round(out), 0, 255).astype(np.uint8)
    out[~mask] = np.asarray(filled)[~mask]
    return out
