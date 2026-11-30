"""Pure numpy/PIL helpers for the ViTMatte refinement (no torch: unit-tested outside ComfyUI).

trimap: 0 = sure background, 128 = to decide (edge band, soft model pixels), 255 = sure subject.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageFilter

BG, UNKNOWN, FG = 0, 128, 255


def _morph(binary: np.ndarray, radius: int, grow: bool) -> np.ndarray:
    if radius <= 0:
        return binary
    img = Image.fromarray((binary * 255).astype(np.uint8))
    f = ImageFilter.MaxFilter(2 * radius + 1) if grow else ImageFilter.MinFilter(2 * radius + 1)
    return np.asarray(img.filter(f)) > 127


def make_trimap(mask: np.ndarray, band: int) -> np.ndarray:
    """Unknown band of `band` px each side of the model's edge, plus every soft model pixel."""
    m = np.asarray(mask)
    hard = m >= 128
    sure_fg = _morph(hard, band, grow=False) & (m >= 230)
    sure_bg = ~_morph(hard, band, grow=True) & (m <= 25)
    t = np.full(m.shape, UNKNOWN, np.uint8)
    t[sure_fg] = FG
    t[sure_bg] = BG
    soft = (m > 25) & (m < 230)
    t[soft] = UNKNOWN
    return t


def tile_plan(trimap: np.ndarray, tile: int = 512, overlap: int = 64) -> list[tuple[int, int, int, int]]:
    """Tiles (y0, x0, y1, x1) of at most `tile` px that together cover every unknown pixel."""
    h, w = trimap.shape
    step = tile - overlap
    unknown = trimap == UNKNOWN
    tiles = []
    for y0 in range(0, max(h - overlap, 1), step):
        for x0 in range(0, max(w - overlap, 1), step):
            y1, x1 = min(y0 + tile, h), min(x0 + tile, w)
            y0c, x0c = max(0, y1 - tile), max(0, x1 - tile)  # full-size tiles at the borders too
            if unknown[y0c:y1, x0c:x1].any():
                tiles.append((y0c, x0c, y1, x1))
    return tiles


def merge_tiles(trimap: np.ndarray, tiles, results) -> np.ndarray:
    """Alpha (uint8): sure regions from the trimap, the band from the model (overlaps blended with
    weights that fade towards tile borders, so seams do not show)."""
    h, w = trimap.shape
    acc = np.zeros((h, w), np.float64)
    wsum = np.zeros((h, w), np.float64)
    for (y0, x0, y1, x1), r in zip(tiles, results):
        th, tw = y1 - y0, x1 - x0
        wy = np.minimum(np.arange(th) + 1, np.arange(th)[::-1] + 1).astype(np.float64)
        wx = np.minimum(np.arange(tw) + 1, np.arange(tw)[::-1] + 1).astype(np.float64)
        wt = np.minimum.outer(wy, wx)
        acc[y0:y1, x0:x1] += np.asarray(r, np.float64) * wt
        wsum[y0:y1, x0:x1] += wt
    band = np.where(wsum > 0, acc / np.maximum(wsum, 1e-9), trimap / 255.0)
    a = np.where(trimap == FG, 1.0, np.where(trimap == BG, 0.0, band))
    return np.clip(np.round(a * 255), 0, 255).astype(np.uint8)


# BiRefNet_HR activations grow with the square of the working size: measured on an RTX 3080 with autocast fp16,
# 8.67 GB at 2048 px, 6.64 GB at 1792, 4.88 GB at 1536, 2.17 GB at 1024 (about 2.07 GB per megapixel).
# Past the free VRAM, Windows pages the card to system memory: the GPU shows 100 % and a cut-out takes minutes.
_BIREFNET_GB_PER_MPX = 2.07
_BIREFNET_MARGIN_GB = 0.6   # the model weights (0.4 GB) and the resize to the image size


def birefnet_bytes(size: int) -> int:
    """VRAM a BiRefNet pass at size x size needs, weights included."""
    return int((_BIREFNET_GB_PER_MPX * size * size / 2 ** 20 + _BIREFNET_MARGIN_GB) * 1024 ** 3)


def pick_resolution(requested: int, free_bytes: int, floor: int = 1024, step: int = 256) -> int:
    """The largest working size <= requested that fits in free_bytes, in steps of `step`, never below `floor`
    (a request already below the floor is kept)."""
    if requested <= floor:
        return requested
    size = requested
    while size > floor and birefnet_bytes(size) > free_bytes:
        size = max(floor, (size - 1) // step * step)
    return size
