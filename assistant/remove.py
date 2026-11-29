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


def erase_mask(sel: np.ndarray, obj: np.ndarray | None, min_frac: float = 0.0015, max_frac: float = 0.85,
               min_px: int = 64):
    """(pixels to erase, 'objet' | 'sélection'). The object SAM found, with a margin, when it is credible
    (a real part of the selection, not the surface around it); otherwise the whole selection."""
    area = max(int(sel.sum()), 1)
    if obj is None:
        return sel.copy(), "sélection"
    o = obj & _grow(sel, 2)
    frac = o.sum() / area
    # a small lamp in a big selection drawn around its flare is a real object (its light effects are
    # attached separately); below a few dozen pixels it is noise
    if not (min_frac <= frac <= max_frac) or o.sum() < min_px:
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


def effect_region(img: np.ndarray, fill: np.ndarray, sel: np.ndarray, obj: np.ndarray,
                  strong: float = 0.08, weak: float = 0.06, glow_ratio: float = 1.15) -> np.ndarray:
    """What the object casts on its surroundings, compared with the bare surface (`fill`, a first removal
    of the whole selection):
    - shadows: darker pixels close to the object (within ~0.6 of its radius);
    - glows, flares, reflections: brighter pixels connected to the object, at any distance, only when the
      object emits light (its immediate surroundings are clearly brighter than the bare surface).
    Hysteresis for the brighter part: clear deviations start a region, faint ones (ray tips) extend it."""
    from .matte import _components
    lum = lambda a: np.asarray(a, dtype=np.float64)[..., :3] @ np.array([0.299, 0.587, 0.114])  # noqa: E731
    L, base = lum(img), np.maximum(lum(fill), 1.0)
    rel = (L - base) / base
    r_eq = math.sqrt(max(obj.sum(), 1) / math.pi)
    reach = max(8, round(0.6 * r_eq))
    shadow = (rel < -0.12) & sel & ~obj & _grow(obj, reach)

    ring = _grow(obj, max(3, round(0.3 * r_eq))) & ~obj & sel
    emits = ring.any() and np.median(L[ring] / base[ring]) > glow_ratio
    if not emits:
        return shadow

    cand = (rel > weak) & sel & ~obj
    sure = (rel > strong) & sel & ~obj
    h, w = cand.shape
    f = max(1, int(np.ceil(max(h, w) / 400)))
    hh, ww = h // f * f, w // f * f

    def shrink(b):
        return b[:hh, :ww].reshape(hh // f, f, ww // f, f).any((1, 3))

    small, small_sure = shrink(cand), shrink(sure)
    seed_small = shrink(_grow(obj, max(2, f)))
    # thin diagonal rays touch only by corners: grow by 1 px so they stay connected to the object
    lab, _ = _components(_grow(small, 1) | seed_small)
    keep = np.unique(lab[seed_small & (lab > 0)])
    attached_small = np.isin(lab, keep[keep > 0])
    lab2, _ = _components(_grow(small, 1) & attached_small)
    real = np.unique(lab2[small_sure & attached_small & (lab2 > 0)])
    attached_small = np.isin(lab2, real[real > 0]) & small
    glow = np.zeros((h, w), bool)
    glow[:hh, :ww] = np.repeat(np.repeat(attached_small, f, 0), f, 1)
    return shadow | (glow & cand)


def membrane_fill(filled: np.ndarray, orig: np.ndarray, mask: np.ndarray, work: int = 160,
                  detail: float = 1.0) -> np.ndarray:
    """Keep the fill's detail (grain, small structures) but replace its smooth colour by a membrane
    (harmonic) interpolation of the surrounding colours: a big LaMa hole often gets a colour blob in
    its middle that a border-only correction cannot reach."""
    if not mask.any():
        return np.asarray(filled).copy()
    ys, xs = np.nonzero(mask)
    h, w = mask.shape
    pad = max(8, int(0.15 * max(ys.max() - ys.min(), xs.max() - xs.min())))
    y0, y1 = max(0, ys.min() - pad), min(h, ys.max() + pad + 1)
    x0, x1 = max(0, xs.min() - pad), min(w, xs.max() + pad + 1)
    rh, rw = y1 - y0, x1 - x0
    s = float(min(1.0, work / max(rh, rw)))
    sh, sw = max(4, round(rh * s)), max(4, round(rw * s))
    o_reg = Image.fromarray(np.asarray(orig)[y0:y1, x0:x1])
    f_reg = np.asarray(filled)[y0:y1, x0:x1].astype(np.float64)
    m_reg = mask[y0:y1, x0:x1]
    u = np.asarray(o_reg.resize((sw, sh), Image.LANCZOS), np.float64)
    ms = np.asarray(Image.fromarray((m_reg * 255).astype(np.uint8)).resize((sw, sh), Image.BILINEAR)) > 40
    ms[0, :] = ms[-1, :] = False
    ms[:, 0] = ms[:, -1] = False
    if ms.any():
        u[ms] = u[~ms].mean(0)
        for _ in range(6 * max(sh, sw)):  # Jacobi relaxation: the hole takes the smooth interpolation
            avg = (np.roll(u, 1, 0) + np.roll(u, -1, 0) + np.roll(u, 1, 1) + np.roll(u, -1, 1)) / 4
            u[ms] = avg[ms]
    smooth_new = np.stack([np.asarray(Image.fromarray(u[..., c].astype(np.float32), "F").resize((rw, rh), Image.BICUBIC))
                           for c in range(3)], -1)
    sigma = float(max(1.5, 1.5 / s))
    from .matte import box
    rb = max(1, round(sigma))
    f_low = box(box(box(f_reg, rb), rb), rb)  # three box passes ~ a gaussian of that size
    new = smooth_new + detail * (f_reg - f_low)
    out = np.asarray(filled).copy()
    reg = out[y0:y1, x0:x1]
    reg[m_reg] = np.clip(np.round(new[m_reg]), 0, 255).astype(np.uint8)
    out[y0:y1, x0:x1] = reg
    return out


def surround_is_smooth(img: np.ndarray, mask: np.ndarray, max_edges: float = 0.02) -> bool:
    """True when the area around the fill has almost no edges (plain ceiling, wall): there the membrane
    fill is the best finish; with structures around (floor boards, a wall/floor line) it would blur them."""
    from .matte import box
    g = box(np.asarray(img, np.float64)[..., :3] @ np.array([0.299, 0.587, 0.114]), 1)
    gx = np.abs(np.diff(g, axis=1, append=g[:, -1:]))
    gy = np.abs(np.diff(g, axis=0, append=g[-1:]))
    ring = _grow(mask, 20) & ~mask
    if not ring.any():
        return False
    return float((np.hypot(gx, gy) > 4)[ring].mean()) < max_edges
