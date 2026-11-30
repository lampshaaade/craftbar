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


def clean_islands(mask: np.ndarray, keep_frac: float = 0.05, hole_frac: float = 0.01,
                  link: int = 16, solid: float = 235, img: np.ndarray | None = None,
                  same_colour: float = 40.0) -> np.ndarray:
    """Drop separate specks smaller than keep_frac of the biggest part, fill enclosed pinholes smaller
    than hole_frac of the image. Works on a reduced copy (labels only), applied at full resolution.
    Hair-safe: parts are linked through faint alpha (a curl hanging on faint strands is hair, not a
    speck), and only holes ringed by solid subject are filled (a gap seen through curls is background).
    With `img`, a hole is filled only when it shows the same thing as the subject around it (a model
    miss in fur); background seen between two fingers stays a hole."""
    m = np.asarray(mask)
    h, w = m.shape
    f = max(1, int(np.ceil(max(h, w) / 400)))
    hh, ww = h // f * f, w // f * f
    blocks = m[:hh, :ww].reshape(hh // f, f, ww // f, f)
    small_any = blocks.max((1, 3)) >= link
    small_bg = blocks.min((1, 3)) < 128
    small_mean = blocks.mean((1, 3))
    small_rgb = None
    if img is not None:
        rgb = np.asarray(img, np.float64)[:hh, :ww, :3]
        small_rgb = rgb.reshape(hh // f, f, ww // f, f, 3).mean((1, 3))

    def up(b):
        big = np.repeat(np.repeat(b, f, 0), f, 1)
        out = np.zeros((h, w), bool)
        out[:hh, :ww] = big
        return out

    out = m.copy()
    lab, sizes = _components(small_any)
    if sizes:
        biggest = max(sizes)
        drop = np.isin(lab, [i + 1 for i, s in enumerate(sizes) if s < keep_frac * biggest])
        out[up(drop)] = 0   # blocks of a dropped part only hold that part (others are < link away)
    lab, sizes = _components(small_bg)
    border = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) - {0}
    limit = hole_frac * small_bg.size
    fill_ids = []
    for i, size in enumerate(sizes):
        n = i + 1
        if size >= limit or n in border:
            continue
        hole = lab == n
        ys, xs = np.nonzero(hole)
        y0, y1, x0, x1 = max(0, ys.min() - 1), ys.max() + 2, max(0, xs.min() - 1), xs.max() + 2
        sub = hole[y0:y1, x0:x1]
        grown = sub.copy()
        grown[1:] |= sub[:-1]; grown[:-1] |= sub[1:]
        grown[:, 1:] |= sub[:, :-1]; grown[:, :-1] |= sub[:, 1:]
        ring = grown & ~sub
        if not ring.any() or small_mean[y0:y1, x0:x1][ring].mean() < solid:
            continue
        if small_rgb is not None:
            inside = small_rgb[y0:y1, x0:x1][sub].mean(0)
            around = np.median(small_rgb[y0:y1, x0:x1][ring], axis=0)
            if np.sqrt(((inside - around) ** 2).sum()) > same_colour:
                continue
        fill_ids.append(n)
    holes = np.isin(lab, fill_ids)
    fill = up(holes) & (m < 128)
    out[fill] = 255
    return out


def _normalised_mean(img, weight, r):
    num = box(img * weight[..., None], r)
    den = box(weight, r)
    return num / np.maximum(den, 1e-6)[..., None], den


def _tent(a, r):
    """Box filter applied twice: a window that fades to zero at its edge instead of cutting."""
    h = max(1, r // 2)
    return box(box(a, h), h)


def _local_mean(I, weight, r, widen=(4, 16)):
    """Weighted local mean of I that reaches further where no weighted pixel is close. Every range is
    computed with fading windows and mixed with weights that drop with the range (1, 0.1, 0.01...), so
    near pixels dominate where they exist and the result changes smoothly where they run out (a hard
    switch, or a window with hard edges, draws rectangles). Also returns the largest coverage found
    (0 = no weighted pixel at any range)."""
    num = _tent(I * weight[..., None], r)
    den = _tent(weight, r)
    reach = den.copy()
    for i, k in enumerate(widen, 1):
        c = 10.0 ** (-i)
        d2 = _tent(weight, k * r)
        num += c * _tent(I * weight[..., None], k * r)
        den += c * d2
        reach = np.maximum(reach, d2)
    return num / np.maximum(den, 1e-12)[..., None], reach


def colour_alpha(img: np.ndarray, alpha: np.ndarray, min_contrast: float = 35.0, max_noise: float = 6.0) -> np.ndarray:
    """On a plain background (studio wall, sky), the colour says how much of a pixel is subject:
    I = a·F + (1-a)·B, so a is the position of I between the local background colour B and the local
    subject colour F. In the soft band of the model's alpha this replaces the model's guess: the smoke
    the model leaves between hairs goes, faint strands it blurred come back. Busy backgrounds or
    subject colours too close to the background keep the model's alpha."""
    I = np.asarray(img, dtype=np.float64)[..., :3]
    a = np.asarray(alpha, dtype=np.float64) / 255.0
    h, w = a.shape
    # local colours change slowly: computed on a reduced grid (block means), only the final
    # per-pixel position between them is computed at full resolution
    f = max(1, int(np.ceil(max(h, w) / 700)))
    hh, ww = -(-h // f) * f, -(-w // f) * f

    def shrink(x):
        x = np.pad(x, [(0, hh - h), (0, ww - w)] + [(0, 0)] * (x.ndim - 2), mode="edge")
        return x.reshape(hh // f, f, ww // f, f, *x.shape[2:]).mean((1, 3))

    def grow(x):
        return np.repeat(np.repeat(x, f, 0), f, 1)[:h, :w]

    Is, As = shrink(I), shrink(a)
    r = max(8, round(0.015 * max(Is.shape[:2])))
    bg = (As < 0.03).astype(np.float64)
    B, bden = _local_mean(Is, bg, r)
    lum = Is @ GREY_W
    m1, _ = _local_mean(lum[..., None], bg, r)
    m2, _ = _local_mean((lum ** 2)[..., None], bg, r)
    noise = grow(np.sqrt(np.maximum(m2[..., 0] - m1[..., 0] ** 2, 0)))
    F, fden = _local_mean(Is, (As > 0.95).astype(np.float64), r, widen=(4, 16, 64))
    B, F, bden, fden = grow(B), grow(F), grow(bden), grow(fden)
    d = F - B
    n2 = (d * d).sum(-1)
    ac = np.clip(((I - B) * d).sum(-1) / np.maximum(n2, 1e-6), 0, 1)
    ac = np.where(ac < 0.04, 0.0, ac)
    trust = (np.clip((max_noise * 2 - noise) / max_noise, 0, 1)
             * np.clip((np.sqrt(n2) - min_contrast) / min_contrast, 0, 1)
             * (bden > 1e-3) * (fden > 1e-3))
    band = (a > 0.01) & (a < 0.97)
    # fade the correction out towards the model's solid part: no visible line where it stops (dense
    # blond hair has near-white highlights, so the colour cannot judge solid areas)
    trust = trust * np.clip((0.97 - a) / 0.15, 0, 1)
    out = np.where(band, trust * ac + (1 - trust) * a, a)
    return np.clip(np.round(out * 255), 0, 255).astype(np.uint8)


def _grow_mask(b: np.ndarray, n: int) -> np.ndarray:
    from PIL import Image, ImageFilter
    return np.asarray(Image.fromarray((b * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(2 * n + 1))) > 0


def open_background_gaps(img: np.ndarray, alpha: np.ndarray, tol: float = 20.0, ring_min: float = 70.0,
                         max_frac: float = 2e-4, pale_max: float = 0.55,
                         catch_ring: float = 10.0) -> np.ndarray:
    """Background seen through jewellery, between fingers... that the model called solid: small patches
    with the background's colour, flat, inside the subject, whose surroundings are clearly not
    background-coloured (gold links, skin, shadow). A pearl's highlight also has the background's colour
    but sits on the pale pearl (surroundings close to the background): it stays, as does an eye's catchlight
    (brighter than the background, on a dark pupil). Big patches (a white garment) stay too."""
    I = np.asarray(img, dtype=np.float64)[..., :3]
    a = np.asarray(alpha)
    h, w = a.shape
    f = max(1, int(np.ceil(max(h, w) / 700)))
    Is, As = I[::f, ::f], a[::f, ::f] / 255.0
    r = max(8, round(0.015 * max(Is.shape[:2])))
    B, den = _local_mean(Is, (As < 0.03).astype(np.float64), r, widen=(4, 16, 64))
    if (den < 1e-3).all():
        return a.copy()
    B = np.repeat(np.repeat(B, f, 0), f, 1)[:h, :w]
    dist = np.sqrt(((I - B) ** 2).sum(-1))
    cand = (dist < tol) & (a >= 128)
    out = a.copy()
    if not cand.any():
        return out
    lum = I @ GREY_W
    ys, xs = np.nonzero(cand)
    # a margin around the candidates: each hole's rim and the jewel around it must be reachable
    y0, y1 = max(0, ys.min() - 12), min(h, ys.max() + 13)
    x0, x1 = max(0, xs.min() - 12), min(w, xs.max() + 13)
    from PIL import Image, ImageFilter
    c_crop = cand[y0:y1, x0:x1]
    # thin diagonal slivers (between a finger and the chin) only touch by corners: link them by 1 px
    linked = np.asarray(Image.fromarray((c_crop * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(3))) > 0
    lab, _ = _components(linked)
    limit = max(1500, max_frac * h * w)
    for i in range(lab.max()):
        m = (lab == i + 1) & c_crop
        size = int(m.sum())
        if size < 6 or size > limit:
            continue
        my, mx = np.nonzero(m)
        by0, by1 = max(0, my.min() - 10), min(m.shape[0], my.max() + 11)
        bx0, bx1 = max(0, mx.min() - 10), min(m.shape[1], mx.max() + 11)
        sub = m[by0:by1, bx0:bx1]
        grown = np.asarray(Image.fromarray((sub * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(7))) > 0
        ring = grown & ~sub
        gy, gx = y0 + by0, x0 + bx0
        dsub = dist[gy:gy + sub.shape[0], gx:gx + sub.shape[1]]
        if not ring.any() or np.median(dsub[ring]) < ring_min:
            continue
        if lum[gy:gy + sub.shape[0], gx:gx + sub.shape[1]][sub].std() > 8:
            continue
        # a catchlight (an eye's highlight, a glint on black glass) is the subject's own light: brighter
        # than the backdrop, on a near-black pupil. Background seen through a hole is never brighter.
        # (its clipped core is too bright to be a candidate: judge the pupil a few pixels out)
        lsub = lum[gy:gy + sub.shape[0], gx:gx + sub.shape[1]]
        pupil = _grow_mask(sub, 8) & ~_grow_mask(sub, 4)
        if (pupil.any() and np.median(lsub[pupil]) < catch_ring
                and lsub[_grow_mask(sub, 3)].max() > (B[gy:gy + sub.shape[0], gx:gx + sub.shape[1]][sub] @ GREY_W).mean() + 6):
            continue
        # a pearl's highlight sits on a pale neutral body (even a shaded pearl): mostly light, unsaturated
        # pixels around it; a hole is ringed by gold, skin or shadow
        Iring = I[gy:gy + sub.shape[0], gx:gx + sub.shape[1]][ring]
        pale = ((Iring.max(-1) - Iring.min(-1) < 35) & (Iring @ GREY_W > 120)).mean()
        if pale > pale_max:
            continue
        # soft edge from the exact local mix: each edge pixel lies between the colour seen through the
        # hole and the colour of the jewel/skin around it; its position between them is its opacity
        Isub = I[gy:gy + sub.shape[0], gx:gx + sub.shape[1]]
        hole_c = Isub[sub].mean(0)
        # the jewel's own colour, a few pixels out (the first pixels around the hole are still mixed)
        def grow_by(n):
            return np.asarray(Image.fromarray((sub * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(2 * n + 1))) > 0
        outer = grow_by(8) & ~grow_by(4) & (a[gy:gy + sub.shape[0], gx:gx + sub.shape[1]] >= 128)
        around = outer & (dsub > ring_min)
        rim_c = np.median(Isub[around if around.any() else ring], axis=0)
        v = rim_c - hole_c
        proj = np.clip(((Isub - hole_c) * v).sum(-1) / max((v * v).sum(), 1e-6), 0, 1)
        near = grow_by(4)
        o = out[gy:gy + sub.shape[0], gx:gx + sub.shape[1]]
        o[near] = np.minimum(o[near], np.round(proj[near] * 255)).astype(np.uint8)
    return out


def _resize_f(a: np.ndarray, size: tuple[int, int], resample) -> np.ndarray:
    """Resize a float array (h, w) or (h, w, c) to size = (width, height), channel by channel."""
    from PIL import Image
    if (a.shape[1], a.shape[0]) == size:
        return np.asarray(a, np.float64)
    chans = a[..., None] if a.ndim == 2 else a
    out = np.stack([np.asarray(Image.fromarray(np.ascontiguousarray(chans[..., c], np.float32), "F")
                               .resize(size, resample), np.float64) for c in range(chans.shape[-1])], -1)
    return out[..., 0] if a.ndim == 2 else out


def _reduce_weighted(I: np.ndarray, weight: np.ndarray, size: tuple[int, int]):
    """(I, weight) reduced to `size` so that the reduced I x weight is the box average of I x weight:
    weighted local means of the reduced pair match those of the full pair."""
    from PIL import Image
    ws = _resize_f(weight, size, Image.BOX)
    Iw = _resize_f(I * weight[..., None], size, Image.BOX)
    return Iw / np.maximum(ws, 1e-9)[..., None], ws


def _enlarge(a: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    from PIL import Image
    return _resize_f(a, size, Image.BILINEAR)


def decontaminate(img: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    """Estimate the foreground colour F of edge pixels, I = a·F + (1-a)·B, with B the old background
    colour averaged from nearby fully transparent pixels. Solid subject pixels are returned unchanged."""
    I = np.asarray(img, dtype=np.float64)[..., :3]
    a = np.asarray(alpha, dtype=np.float64) / 255.0
    h, w = a.shape
    # The local means vary slowly (windows of 1.5 % of the image and wider): computed on a copy about
    # 700 px wide and enlarged back, they cost a few percent of full resolution; F itself stays per pixel.
    f = max(1, int(np.ceil(max(h, w) / 700)))
    small = (max(1, round(w / f)), max(1, round(h / f)))
    r = max(8, round(0.015 * max(h, w) / f))
    sure_bg = (a < 0.05).astype(np.float64)
    Bs, dens = _local_mean(*_reduce_weighted(I, sure_bg, small), r)   # widened where no background is close
    B, den = _enlarge(Bs, (w, h)), _enlarge(dens, (w, h))
    B = np.where((den < 1e-3)[..., None], I, B)
    F = (I - (1 - a[..., None]) * B) / np.maximum(a, 0.15)[..., None]
    sure_fg = (a > 0.95).astype(np.float64)
    Fes, fdens = _normalised_mean(*_reduce_weighted(I, sure_fg, small), r)
    Fe, fden = _enlarge(Fes, (w, h)), _enlarge(fdens, (w, h))
    Fe = np.where((fden < 1e-3)[..., None], F, Fe)
    F = np.where((a < 0.15)[..., None], Fe, F)
    out = np.where((a >= 0.99)[..., None], I, F)
    out = np.clip(np.round(out), 0, 255).astype(np.uint8)
    out[a >= 0.99] = np.asarray(img)[..., :3][a >= 0.99]
    return out
