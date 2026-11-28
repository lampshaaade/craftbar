"""Pure geometry: crops, generation sizes, masks for expansion, bar placement.

Rects are (x0, y0, x1, y1) unless the name says otherwise; context_rect returns (x, y, w, h).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

TARGET_PX = 1_048_576
MIN_SIDE = 256


def context_rect(sel, canvas):
    """Crop around the selection with max(128 px, half its longest side) of context, clamped."""
    x0, y0, x1, y1 = sel
    cw, ch = canvas
    pad = max(128, int(0.5 * max(x1 - x0, y1 - y0)))
    cx0, cy0 = max(0, x0 - pad), max(0, y0 - pad)
    cx1, cy1 = min(cw, x1 + pad), min(ch, y1 + pad)
    return (cx0, cy0, cx1 - cx0, cy1 - cy0)


def _r16(v: float) -> int:
    return max(16, int(round(v / 16)) * 16)


def gen_size(w: int, h: int, target_px: int = TARGET_PX) -> tuple[int, int]:
    """About target_px pixels, same aspect, sides multiple of 16, short side >= 256."""
    s = math.sqrt(target_px / (w * h))
    gw, gh = _r16(w * s), _r16(h * s)
    if min(gw, gh) < MIN_SIDE:
        long_side = (target_px // MIN_SIDE) // 16 * 16
        ratio = max(w, h) / min(w, h)
        long_side = min(long_side, _r16(MIN_SIDE * ratio))
        gw, gh = (long_side, MIN_SIDE) if w >= h else (MIN_SIDE, long_side)
    return gw, gh


def feather_px(sel) -> int:
    x0, y0, x1, y1 = sel
    return max(4, round(0.02 * max(x1 - x0, y1 - y0)))


@dataclass(frozen=True)
class ExpandPlan:
    old_size: tuple[int, int]
    new_size: tuple[int, int]
    offset: tuple[int, int]  # where the old image's top-left lands in the new canvas


def expand_plan(canvas, frame) -> ExpandPlan | None:
    """Crop frame (document px, may extend beyond the image) -> new canvas, or None if inside."""
    w, h = canvas
    x0, y0, x1, y1 = (int(round(v)) for v in frame)
    if x0 >= 0 and y0 >= 0 and x1 <= w and y1 <= h:
        return None
    return ExpandPlan((w, h), (x1 - x0, y1 - y0), (-x0, -y0))


PRESETS = ("+25", "+50", "1:1", "4:5", "16:9", "9:16")


def expand_preset(canvas, preset: str) -> ExpandPlan:
    w, h = canvas
    if preset in ("+25", "+50"):
        f = 0.25 if preset == "+25" else 0.5
        dx, dy = int(round(w * f)), int(round(h * f))
        return ExpandPlan((w, h), (w + 2 * dx, h + 2 * dy), (dx, dy))
    a, b = (int(v) for v in preset.split(":"))
    r = a / b
    if w / h < r:
        nw, nh = int(round(h * r)), h
    else:
        nw, nh = w, int(round(w / r))
    return ExpandPlan((w, h), (nw, nh), ((nw - w) // 2, (nh - h) // 2))


def expand_mask(plan: ExpandPlan, overlap: int = 8) -> np.ndarray:
    """255 in the added area plus `overlap` px into the old image along edges that border it."""
    nw, nh = plan.new_size
    ow, oh = plan.old_size
    ox, oy = plan.offset
    m = np.full((nh, nw), 255, np.uint8)
    # visible part of the old image in new-canvas coordinates
    x0, y0 = max(0, ox), max(0, oy)
    x1, y1 = min(nw, ox + ow), min(nh, oy + oh)
    if x1 <= x0 or y1 <= y0:
        return m
    # shrink only the sides where something was added
    ix0 = x0 + (overlap if x0 > 0 else 0)
    iy0 = y0 + (overlap if y0 > 0 else 0)
    ix1 = x1 - (overlap if x1 < nw else 0)
    iy1 = y1 - (overlap if y1 < nh else 0)
    if ix1 > ix0 and iy1 > iy0:
        m[iy0:iy1, ix0:ix1] = 0
    return m


def _ssd_map(big: np.ndarray, patch: np.ndarray) -> np.ndarray:
    """Sum of squared differences of `patch` at every valid top-left in `big` (FFT based)."""
    H, W = big.shape
    h, w = patch.shape
    fh, fw = H + h, W + w
    F = np.fft.rfft2
    I = np.fft.irfft2
    corr = I(F(big, (fh, fw)) * np.conj(F(patch, (fh, fw))), (fh, fw))[: H - h + 1, : W - w + 1]
    sq = I(F(big ** 2, (fh, fw)) * np.conj(F(np.ones_like(patch), (fh, fw))), (fh, fw))[: H - h + 1, : W - w + 1]
    return sq - 2 * corr + (patch ** 2).sum()


def locate_offset(old, new) -> tuple[int, int]:
    """Where the old image's top-left lands in `new` (after a crop that grew and/or cut the canvas).

    A central patch of the old image (half its size, always kept by an expanding crop) is found in
    the new canvas by SSD on reduced grey images, then refined at full resolution."""
    g_old = np.asarray(old.convert("L"), dtype=np.float64)
    g_new = np.asarray(new.convert("L"), dtype=np.float64)
    oh, ow = g_old.shape
    ph, pw = max(8, oh // 2), max(8, ow // 2)
    py, px = (oh - ph) // 2, (ow - pw) // 2
    mu = g_old[py: py + ph, px: px + pw].mean()  # centring keeps the FFT sums small and precise
    g_old, g_new = g_old - mu, g_new - mu
    k = max(1, int(np.ceil(max(g_new.shape) / 2048)))
    small_new = g_new[: g_new.shape[0] // k * k, : g_new.shape[1] // k * k]
    small_new = small_new.reshape(small_new.shape[0] // k, k, small_new.shape[1] // k, k).mean((1, 3))
    patch = g_old[py: py + ph, px: px + pw]
    sp = patch[: ph // k * k, : pw // k * k].reshape(ph // k, k, pw // k, k).mean((1, 3))
    m = _ssd_map(small_new, sp)
    y, x = np.unravel_index(np.argmin(m), m.shape)
    best, best_err = None, None
    for yy in range(max(0, y * k - 2 * k), min(g_new.shape[0] - ph, y * k + 2 * k) + 1):
        for xx in range(max(0, x * k - 2 * k), min(g_new.shape[1] - pw, x * k + 2 * k) + 1):
            err = ((g_new[yy: yy + ph, xx: xx + pw] - patch) ** 2).mean()
            if best_err is None or err < best_err:
                best, best_err = (xx, yy), err
    return int(best[0] - px), int(best[1] - py)


def match_error(old, new, offset) -> float:
    """Mean absolute grey difference where the old image overlaps `new` at `offset` (0 = identical).
    A turned crop frame resamples the image, so its error stays high wherever it is placed."""
    g_old = np.asarray(old.convert("L"), dtype=np.float32)
    g_new = np.asarray(new.convert("L"), dtype=np.float32)
    ox, oy = offset
    x0, y0 = max(0, ox), max(0, oy)
    x1, y1 = min(g_new.shape[1], ox + g_old.shape[1]), min(g_new.shape[0], oy + g_old.shape[0])
    if x1 <= x0 or y1 <= y0:
        return 255.0
    a = g_new[y0:y1, x0:x1]
    b = g_old[y0 - oy:y1 - oy, x0 - ox:x1 - ox]
    return float(np.abs(a - b).mean())


def bar_position(view_rect, image_rect, doc_size, sel, bar_size, margin: int = 8) -> tuple[int, int]:
    """Screen position of the bar: under the selection (11 pt gap) or bottom-centre of the image."""
    vx0, vy0, vx1, vy1 = view_rect
    ix0, iy0, ix1, iy1 = image_rect
    dw, dh = doc_size
    bw, bh = bar_size
    sx, sy = (ix1 - ix0) / dw, (iy1 - iy0) / dh
    if sel:
        cx = ix0 + (sel[0] + sel[2]) / 2 * sx
        x = cx - bw / 2
        y = iy0 + sel[3] * sy + 11
    else:
        x = (ix0 + ix1) / 2 - bw / 2
        y = iy1 - 24 - bh
    x = min(max(x, vx0 + margin), vx1 - margin - bw)
    y = min(max(y, vy0 + margin), vy1 - margin - bh)
    return int(round(x)), int(round(y))


def bar_beside(task_bar_rect, bar_size, gap: int = 8) -> tuple[int, int]:
    x0, y0, x1, y1 = task_bar_rect
    bw, bh = bar_size
    return int(round(x1 + gap)), int(round(y0 + ((y1 - y0) - bh) / 2))
