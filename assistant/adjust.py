"""Harmonisation as editable adjustment layers (Curves, Color Balance, Hue/Saturation) clipped to the
target layer, tuned in a closed loop: create, measure PhotoCraft's real output, correct.

PhotoCraft's exact adjustment formulas are not documented, so the loop only assumes each slider
moves its statistic monotonically, and corrects from measurements of the exported composite.
"""
from __future__ import annotations

import numpy as np

from .color import rgb_to_lab

CURVES_NAME = "Harmo · Densité/Définition"
CB_NAME = "Harmo · Balance des blancs"
SAT_NAME = "Harmo · Saturation"

W = np.array([0.299, 0.587, 0.114])
ZONES = {"shadows": (0, 85), "midtones": (85, 170), "highlights": (170, 256)}
CURVE_INPUTS = [0, 32, 64, 96, 128, 160, 192, 224, 255]


def lum(a: np.ndarray) -> np.ndarray:
    return np.asarray(a, dtype=np.float64)[..., :3] @ W


def zone_casts(a: np.ndarray, mask: np.ndarray) -> dict:
    """Mean colour cast (rgb minus luminance) of the masked pixels, per tonal zone with enough pixels."""
    a = np.asarray(a, dtype=np.float64)[..., :3]
    L = lum(a)
    cast = a - L[..., None]
    out = {}
    total = max(int(mask.sum()), 1)
    for z, (lo, hi) in ZONES.items():
        m = mask & (L >= lo) & (L < hi)
        if m.sum() >= max(30, 0.02 * total):
            out[z] = cast[m].mean(0)
    return out


def chroma(a: np.ndarray, mask: np.ndarray) -> float:
    lab = rgb_to_lab(np.clip(np.asarray(a)[..., :3], 0, 255).astype(np.uint8))
    return float(np.sqrt(lab[..., 1] ** 2 + lab[..., 2] ** 2)[mask].mean())


def _curve(k: float, o: float, mt: float) -> list:
    pts = []
    for p in CURVE_INPUTS:
        pts.append([p, int(round(min(255.0, max(0.0, (p - mt) * k + mt + o))))])
    return pts


def harmonize_with_layers(pc, doc: int, target_layer: int, target_mask: np.ndarray, ref_mask: np.ndarray,
                          density=True, definition=True, wb=True, saturation=True, strength: float = 0.7,
                          wb_gain: float = 0.5, contrast_limits=(0.6, 1.6), saturation_limits=(0.7, 1.4),
                          iterations: int = 4) -> list:
    """Create the clipped adjustment layers for the ticked aspects on `target_layer`; return their ids."""
    s = float(min(max(strength, 0.0), 1.0))

    def shot():
        return np.asarray(pc.export_composite(doc), dtype=np.float64)

    img0 = shot()
    ref_L = lum(img0)[ref_mask]
    created, above = [], target_layer

    def add(kind, params, name):
        nonlocal above
        lid = pc.add_adjustment(doc, kind, params, above, name)
        created.append(lid)
        above = lid
        return lid

    # 1. brightness and contrast: one Curves layer, a straight line refined on measurements
    if density or definition:
        L0 = lum(img0)[target_mask]
        mt, st = L0.mean(), max(L0.std(), 1e-3)
        want_m = mt + s * (ref_L.mean() - mt) if density else mt
        kr = float(np.clip(ref_L.std() / st, *contrast_limits))
        want_s = st * (1 + s * (kr - 1)) if definition else st
        k, o = want_s / st, want_m - mt
        lid = add("curves", {"points": _curve(k, o, mt)}, CURVES_NAME)
        for _ in range(iterations):
            L = lum(shot())[target_mask]
            m, sd = L.mean(), max(L.std(), 1e-3)
            if abs(m - want_m) < 0.75 and abs(sd / want_s - 1) < 0.02:
                break
            k = float(np.clip(k * want_s / sd, 0.2, 5))
            o += want_m - m
            pc.set_adjustment(lid, {"points": _curve(k, o, mt)})

    # 2. white balance: Color Balance per tonal zone, half the cast gap (transpose the light, not the colours)
    if wb:
        base = shot()
        cast_t, cast_r = zone_casts(base, target_mask), zone_casts(img0, ref_mask)
        zones = [z for z in ZONES if z in cast_t and z in cast_r]
        if zones:
            want = {z: s * wb_gain * (cast_r[z] - cast_t[z]) for z in zones}
            g = 0.5  # pixel levels per slider unit: a first guess, measured after the first pass

            def centred(x):
                # the same push on all three channels leaves the cast unchanged: centre the triplet so
                # no slider hits its ±100 stop while the others still have room
                x = np.asarray(x, dtype=np.float64)
                return np.clip(x - (x.max() + x.min()) / 2, -100, 100)

            v = {z: centred(want[z] / g) for z in zones}

            def params():
                return {z: [float(round(x, 1)) for x in (v[z] if z in v else (0.0, 0.0, 0.0))] for z in ZONES} | \
                       {"preserveLuminosity": True}

            lid = add("colorBalance", params(), CB_NAME)
            for _ in range(iterations):
                now = zone_casts(shot(), target_mask)
                got = {z: now[z] - cast_t[z] for z in zones if z in now}
                err = {z: want[z] - got[z] for z in got}
                if not err or max(np.abs(e).max() for e in err.values()) < 0.75:
                    break
                num = sum(float(got[z] @ v[z]) for z in got)
                den = sum(float(v[z] @ v[z]) for z in got)
                if den > 1e-6 and num / den > 0.02:
                    g = num / den
                for z in err:
                    v[z] = centred(v[z] + err[z] / g)
                pc.set_adjustment(lid, params())

    # 3. saturation: Hue/Saturation master saturation, toward the reference's chroma (bounded)
    if saturation:
        base = shot()
        c_base, c_ref = chroma(base, target_mask), chroma(img0, ref_mask)
        if c_base > 1e-3:
            want = 1 + s * (float(np.clip(c_ref / c_base, *saturation_limits)) - 1)
            gain = 0.8  # chroma ratio change per 100 units: first guess
            v = float(np.clip((want - 1) / gain * 100, -100, 100))
            lid = add("hueSaturation", {"saturation": round(v, 1)}, SAT_NAME)
            for _ in range(iterations):
                r = chroma(shot(), target_mask) / c_base
                if abs(r - want) < 0.01:
                    break
                if abs(v) > 1 and (r - 1) / (v / 100) > 0.05:
                    gain = (r - 1) / (v / 100)
                v = float(np.clip((want - 1) / gain * 100, -100, 100))
                pc.set_adjustment(lid, {"saturation": round(v, 1)})

    return created
