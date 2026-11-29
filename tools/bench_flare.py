"""Ground-truth benchmark for removing a ceiling light with its glow and flare rays."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np
from PIL import Image, ImageDraw

import assistant.remove as rm
from assistant.actions import Actions
from assistant.comfy import ComfyClient
from assistant.config import PATHS

c = ComfyClient()
A = Actions(None, c)
OUT = str(PATHS.outputs / "remove_case" / "bench")


def lamp(clean, cx, cy, size=26, glow=60, ray_len=260, rays=8):
    a = np.asarray(clean, np.float64).copy()
    h, w = a.shape[:2]
    y, x = np.mgrid[0:h, 0:w]
    r = np.hypot(y - cy, x - cx)
    add = glow * np.exp(-(r / (2.2 * size)) ** 2)
    ang = np.arctan2(y - cy, x - cx)
    width = 0.012 + 0.03 * np.exp(-r / 40)
    ray = (np.abs(np.sin(rays / 2 * ang)) < width) & (r < ray_len)
    add[ray] += 55 * np.exp(-r[ray] / (0.45 * ray_len))
    a += add[..., None] * np.array([1.0, 0.97, 0.9])
    body = r < size
    a[body] = np.array([120, 100, 60]) + 40 * (1 - r[body, None] / size)
    img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    sel = Image.new("L", clean.size, 0)
    ImageDraw.Draw(sel).ellipse((cx - 0.85 * ray_len, cy - 0.75 * ray_len, cx + 0.9 * ray_len, cy + 0.8 * ray_len), fill=255)
    return img, np.asarray(sel) > 127


def object_only(img, fill, sel, obj, **kw):  # the previous behaviour: dark shadows only
    lum = lambda a: np.asarray(a, np.float64)[..., :3] @ np.array([0.299, 0.587, 0.114])  # noqa: E731
    return (lum(img) < 0.88 * np.maximum(lum(fill), 1)) & sel & ~obj & rm._grow(obj, 40)


rows = []
for si in (0, 1):
    clean = Image.open(rf"{OUT}\clean_{si}.png").convert("RGB")
    img, sel = lamp(clean, 520, 260 if si == 0 else 200)
    for mode in ("outil (halos et flares)", "ancien (objet+ombre)", "sélection entière"):
        if mode.startswith("sélection"):
            res = A._remove_core(img, sel)
            # force the whole selection
            orig = rm.choose_erase
            rm.choose_erase = lambda s, cands: (s.copy(), "sélection")
            res = A._remove_core(img, sel)
            rm.choose_erase = orig
        elif mode.startswith("ancien"):
            keep = rm.effect_region
            rm.effect_region = object_only
            res = A._remove_core(img, sel)
            rm.effect_region = keep
        else:
            res = A._remove_core(img, sel)
        out, erase, used = res[0], res[1], res[2]
        err = np.abs(out.astype(float) - np.asarray(clean, float)).mean(-1)[sel].mean()
        print(f"plafond {si} {mode:24s} -> {used:9s} erreur {err:5.1f}")
        rows.append((f"{si} {mode} ({err:.1f})", img, Image.fromarray(out), clean))
S = Image.new("RGB", (3 * 330, 340 * len(rows)), (20, 20, 20))
d = ImageDraw.Draw(S)
for i, (lab, a, b, cl) in enumerate(rows):
    for j, t in enumerate((a, b, cl)):
        S.paste(t.crop((200, 0, 840, 560)).resize((320, 280)), (j * 330, i * 340 + 25))
    d.text((5, i * 340 + 6), f"avant | {lab} | vérité", fill=(240, 240, 240))
S.save(rf"{OUT}\bench_flare.png")
