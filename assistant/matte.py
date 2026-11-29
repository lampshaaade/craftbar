"""Cleaner cut-outs from a model mask: edges re-fitted to the full-resolution image, stray specks and
pinholes removed, and the old background's colour removed from semi-transparent edge pixels."""
from __future__ import annotations

from collections import deque

import numpy as np

GREY_W = np.array([0.299, 0.587, 0.114])


def box(a: np.ndarray, r: int) -> np.ndarray:
    """Mean over a (2r+1)² window, edges normalised by the number of pixels actually covered."""
    a = np.asarray(a, dtype=np.float64)

    def along(x, axis):
        n = x.shape[axis]
        c = np.cumsum(x, axis=axis)
        pad = [(0, 0)] * x.ndim
        pad[axis] = (1, 0)
        c = np.pad(c, pad)
        idx_hi = np.minimum(np.arange(n) + r + 1, n)
        idx_lo = np.maximum(np.arange(n) - r, 0)
        return np.take(c, idx_hi, axis=axis) - np.take(c, idx_lo, axis=axis)

    s = along(along(a, 0), 1)
    ones = np.ones(a.shape[:2])
    cnt = along(along(ones, 0), 1)
    return s / (cnt if a.ndim == 2 else cnt[..., None])


def refine_alpha(img: np.ndarray, mask: np.ndarray, r: int | None = None, eps: float = 1e-4,
                 model_size: int = 1024) -> np.ndarray:
    """Guided filter (He et al.): the soft, upscaled model mask re-fitted to the image's own edges.
    The radius covers the band the model could not resolve: wider when the mask was computed at a
    lower resolution than the image (`model_size`)."""
    h, w = mask.shape
    side = max(h, w)
    if r is None:
        if side <= 1.6 * model_size:
            # barely upscaled: the model's edge is already sharp; refining would only soften it
            return np.asarray(mask, dtype=np.uint8).copy()
        r = max(4, round(0.006 * side), int(np.ceil(3 * side / model_size)) + 2)
    # colour guide: a brown paw on light wood differs in hue more than in brightness
    I = np.asarray(img, dtype=np.float64)[..., :3] / 255.0
    p = np.asarray(mask, dtype=np.float64) / 255.0
    mI, mp = box(I, r), box(p, r)
    cov = box(I * p[..., None], r) - mI * mp[..., None]
    sigma = np.empty(p.shape + (3, 3))
    for i in range(3):
        for j in range(i, 3):
            v = box(I[..., i] * I[..., j], r) - mI[..., i] * mI[..., j]
            sigma[..., i, j] = sigma[..., j, i] = v
    sigma += eps * np.eye(3)
    a = np.linalg.solve(sigma, cov[..., None])[..., 0]
    b = mp - (a * mI).sum(-1)
    q = (box(a, r) * I).sum(-1) + box(b, r)
    # keep what the model was sure about; the filter only decides the uncertain band
    q = np.where(p > 0.98, np.maximum(q, p), q)
    q = np.where(p < 0.02, np.minimum(q, p), q)
    return np.clip(np.round(q * 255), 0, 255).astype(np.uint8)


def _components(binary: np.ndarray) -> tuple[np.ndarray, list[int]]:
    lab = np.zeros(binary.shape, dtype=np.int32)
    sizes = []
    h, w = binary.shape
    for y0, x0 in zip(*np.nonzero(binary)):
        if lab[y0, x0]:
            continue
        n = len(sizes) + 1
        lab[y0, x0] = n
        q, size = deque([(y0, x0)]), 0
        while q:
            y, x = q.popleft()
            size += 1
            for yy, xx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= yy < h and 0 <= xx < w and binary[yy, xx] and not lab[yy, xx]:
                    lab[yy, xx] = n
                    q.append((yy, xx))
        sizes.append(size)
    return lab, sizes


def clean_islands(mask: np.ndarray, keep_frac: float = 0.05, hole_frac: float = 0.01) -> np.ndarray:
    """Drop separate specks smaller than keep_frac of the biggest part, fill enclosed holes smaller than
    hole_frac of the image. Works on a reduced copy (labels only), applied at full resolution."""
    m = np.asarray(mask)
    h, w = m.shape
    f = max(1, int(np.ceil(max(h, w) / 400)))
    small_fg = m[: h // f * f, : w // f * f].reshape(h // f, f, w // f, f).max((1, 3)) >= 128
    small_bg = m[: h // f * f, : w // f * f].reshape(h // f, f, w // f, f).min((1, 3)) < 128

    def up(b):
        big = np.repeat(np.repeat(b, f, 0), f, 1)
        out = np.zeros((h, w), bool)
        out[: big.shape[0], : big.shape[1]] = big
        return out

    out = m.copy()
    lab, sizes = _components(small_fg)
    if sizes:
        biggest = max(sizes)
        drop = np.isin(lab, [i + 1 for i, s in enumerate(sizes) if s < keep_frac * biggest])
        out[up(drop)] = 0
    lab, sizes = _components(small_bg)
    border = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) - {0}
    limit = hole_frac * small_bg.size
    holes = np.isin(lab, [i + 1 for i, s in enumerate(sizes) if s < limit and (i + 1) not in border])
    fill = up(holes) & (m < 128)
    out[fill] = 255
    return out


def _normalised_mean(img, weight, r):
    num = box(img * weight[..., None], r)
    den = box(weight, r)
    return num / np.maximum(den, 1e-6)[..., None], den


def decontaminate(img: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    """Estimate the foreground colour F of edge pixels, I = a·F + (1-a)·B, with B the old background
    colour averaged from nearby fully transparent pixels. Solid subject pixels are returned unchanged."""
    I = np.asarray(img, dtype=np.float64)[..., :3]
    a = np.asarray(alpha, dtype=np.float64) / 255.0
    h, w = a.shape
    r = max(8, round(0.015 * max(h, w)))
    sure_bg = (a < 0.05).astype(np.float64)
    B, den = _normalised_mean(I, sure_bg, r)
    for rr in (4 * r, 16 * r):  # widen where no background pixel was close enough
        missing = den < 1e-3
        if not missing.any():
            break
        B2, den2 = _normalised_mean(I, sure_bg, rr)
        B[missing], den[missing] = B2[missing], den2[missing]
    B = np.where((den < 1e-3)[..., None], I, B)
    F = (I - (1 - a[..., None]) * B) / np.maximum(a, 0.15)[..., None]
    sure_fg = (a > 0.95).astype(np.float64)
    Fe, fden = _normalised_mean(I, sure_fg, r)
    Fe = np.where((fden < 1e-3)[..., None], F, Fe)
    F = np.where((a < 0.15)[..., None], Fe, F)
    out = np.where((a >= 0.99)[..., None], I, F)
    out = np.clip(np.round(out), 0, 255).astype(np.uint8)
    out[a >= 0.99] = np.asarray(img)[..., :3][a >= 0.99]
    return out
