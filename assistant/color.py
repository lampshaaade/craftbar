"""Colour harmonisation between a subject and its background (statistical transfer in CIE Lab).

Each option matches one statistic of the target region to the reference region:
  density     -> L mean        (overall brightness)
  definition  -> L std         (contrast)
  wb          -> a/b means     (white balance / colour cast)
  saturation  -> a/b spread    (colourfulness)
"""
from __future__ import annotations

import numpy as np

# sRGB D65
_M = np.array([[0.4124564, 0.3575761, 0.1804375],
               [0.2126729, 0.7151522, 0.0721750],
               [0.0193339, 0.1191920, 0.9503041]])
_MI = np.linalg.inv(_M)
_WHITE = np.array([0.95047, 1.0, 1.08883])


def _lin(c):
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _gamma(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def rgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    xyz = _lin(rgb.astype(np.float64) / 255.0) @ _M.T / _WHITE
    d = 6 / 29
    f = np.where(xyz > d ** 3, np.cbrt(xyz), xyz / (3 * d * d) + 4 / 29)
    L = 116 * f[..., 1] - 16
    a = 500 * (f[..., 0] - f[..., 1])
    b = 200 * (f[..., 1] - f[..., 2])
    return np.stack([L, a, b], -1)


def lab_to_rgb(lab: np.ndarray) -> np.ndarray:
    fy = (lab[..., 0] + 16) / 116
    fx = fy + lab[..., 1] / 500
    fz = fy - lab[..., 2] / 200
    f = np.stack([fx, fy, fz], -1)
    d = 6 / 29
    xyz = np.where(f > d, f ** 3, 3 * d * d * (f - 4 / 29)) * _WHITE
    rgb = _gamma(xyz @ _MI.T)
    return np.clip(np.round(rgb * 255), 0, 255).astype(np.uint8)


def _stats(lab, mask):
    px = lab[mask] if mask is not None else lab.reshape(-1, 3)
    if len(px) < 16:
        raise ValueError("not enough pixels to measure")
    return px.mean(0), px.std(0)


# Compositing-style limits: transpose the difference of lighting, do not copy the other layer's colours
# (a ginger cat in a blue scene gets a cool cast; it must not turn blue).
NATURAL = dict(wb_gain=0.5, contrast_limits=(0.6, 1.6), saturation_limits=(0.7, 1.4))


def transfer(target: np.ndarray, target_mask, ref: np.ndarray, ref_mask, strength: float = 1.0,
             density: bool = True, definition: bool = True, wb: bool = True, saturation: bool = True,
             wb_gain: float = 1.0, contrast_limits=(0.2, 10.0), saturation_limits=(0.2, 5.0)) -> np.ndarray:
    """`target` (uint8 RGB) adjusted so the chosen statistics of its masked region match those of
    `ref`'s masked region. Pixels outside `target_mask` are returned unchanged."""
    if strength <= 0:
        return target.copy()
    lt, lr = rgb_to_lab(target), rgb_to_lab(ref)
    (mt, st), (mr, sr) = _stats(lt, target_mask), _stats(lr, ref_mask)
    new = lt.copy()
    k = float(np.clip(sr[0] / max(st[0], 1e-3), *contrast_limits)) if definition else 1.0
    new[..., 0] = (lt[..., 0] - mt[0]) * k + (mr[0] if density else mt[0])
    chroma_t = np.sqrt(st[1] ** 2 + st[2] ** 2)
    chroma_r = np.sqrt(sr[1] ** 2 + sr[2] ** 2)
    s = float(np.clip(chroma_r / max(chroma_t, 1e-3), *saturation_limits)) if saturation else 1.0
    for c in (1, 2):
        centre = mt[c] + wb_gain * (mr[c] - mt[c]) if wb else mt[c]
        new[..., c] = (lt[..., c] - mt[c]) * s + centre
    out = lab_to_rgb(lt + min(strength, 1.0) * (new - lt))
    if target_mask is not None:
        out = np.where(target_mask[..., None], out, target)
    return out
