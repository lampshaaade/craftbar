"""Ground-truth benchmark for object removal: clean generated interiors + pasted objects (with a cast
shadow), rough elliptical selections, error measured against the clean image."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from assistant import prompts, workflows
from assistant.comfy import ComfyClient
from assistant.config import PATHS
from assistant.remove import choose_erase, grain_match, prompt_points

c = ComfyClient()
OUT = str(PATHS.outputs / "remove_case" / "bench")
import os
os.makedirs(OUT, exist_ok=True)

SCENES = [
    "photo of an empty modern living room, white wall, light oak parquet floor, soft daylight, interior architecture photography",
    "photo of a minimalist hallway, smooth beige ceiling and white walls, warm light, interior architecture photography",
]
SIG = "1.0, 0.978453, 0.95418, 0.926626, 0.89508, 0.845148, 0.704534, 0.414568, 0"


def gen(prompt, seed):
    return c.run(workflows.build("qwen_t2i", PROMPT=prompt, SEED=seed, W=1024, H=1024))[0].convert("RGB")


# objects: the bowl (SAM in the cat photo) and a small cut-out cat
cat = Image.open(Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "cat.png").convert("RGB")
upc = c.upload(cat, "bench_cat.png")
bowl_m = c.run(workflows.build("sam3_points", IMAGE=upc, POS=json.dumps([{"x": 190, "y": 800}]), NEG="[]"))[0].convert("L")
cat_m = c.run(workflows.build("matte_hr", IMAGE=upc))[0].convert("L").resize(cat.size)
bowl = cat.copy(); bowl.putalpha(bowl_m.resize(cat.size)); bowl = bowl.crop(bowl.getbbox())
kitty = cat.copy(); kitty.putalpha(cat_m); kitty = kitty.crop(kitty.getbbox()).resize((180, 230))
OBJECTS = [("bol", bowl.resize((240, int(240 * bowl.height / bowl.width)))), ("chat", kitty)]


def composite(clean, obj, at):
    img = clean.copy()
    sh = Image.new("L", clean.size, 0)  # soft contact shadow under the object
    ox, oy = at
    ImageDraw.Draw(sh).ellipse((ox - 10, oy + obj.height - 25, ox + obj.width + 30, oy + obj.height + 20), fill=110)
    sh = sh.filter(ImageFilter.GaussianBlur(12))
    img = Image.composite(Image.new("RGB", img.size, (0, 0, 0)), img, sh)
    img.paste(obj, at, obj)
    sel = Image.new("L", clean.size, 0)
    pad = 0.22
    ImageDraw.Draw(sel).ellipse((ox - pad * obj.width, oy - pad * obj.height, ox + (1 + pad) * obj.width + 20,
                                 oy + (1 + pad) * obj.height + 25), fill=255)
    return img, np.asarray(sel) > 127


from assistant.actions import Actions
A = Actions(None, c)


def run(img, sel, mode):
    if mode.startswith("Outil"):
        res, erase, used, k = A._remove_core(img, sel)
        return res, used
    up = c.upload(img, "bench_img.png")
    if mode == "LaMa sélection":
        erase, used = sel, "sélection"
    else:
        pos, neg = prompt_points(sel)
        cands = []
        for negs in ([], neg):
            o = c.run(workflows.build("sam3_points", IMAGE=up, POS=json.dumps(pos), NEG=json.dumps(negs)))[0]
            cands.append(np.asarray(o.convert("L").resize(img.size)) > 127)
            if choose_erase(sel, cands[-1:])[1] == "objet":
                break
        erase, used = choose_erase(sel, cands)
    mup = c.upload(Image.fromarray((erase * 255).astype(np.uint8)), "bench_m.png")
    if mode.startswith("Qwen"):
        ref = img.copy(); ref.paste((128, 128, 128), mask=Image.fromarray((erase * 255).astype(np.uint8)))
        out = c.run(workflows.build("qwen_fill", IMAGE=up, REF=c.upload(ref, "bench_ref.png"), MASK=mup,
                                    PROMPT=prompts.fill_prompt(""), SEED=7))[0].convert("RGB").resize(img.size)
    else:
        out = c.run(workflows.build("lama_inpaint", IMAGE=up, MASK=mup))[0].convert("RGB")
    res = np.where(erase[..., None], np.asarray(out), np.asarray(img))
    return grain_match(res, np.asarray(img), erase), used


rows = []
for si, prompt in enumerate(SCENES):
    clean = gen(prompt, 11 + si)
    clean.save(rf"{OUT}\clean_{si}.png")
    for oi, (oname, obj) in enumerate(OBJECTS):
        at = (420 + 120 * oi - 60 * si, 600 if si == 0 else 380)
        img, sel = composite(clean, obj, at)
        for mode in ("Outil objet+ombre", "LaMa sélection"):
            res, used = run(img, sel, mode)
            err = np.abs(res.astype(float) - np.asarray(clean, float)).mean(-1)
            mae = err[sel].mean()
            print(f"scène {si} {oname:5s} {mode:20s} -> {used:9s} erreur moyenne dans la sélection {mae:5.1f}")
            Image.fromarray(res).save(rf"{OUT}\res_{si}_{oname}_{mode.split()[0]}_{mode.split()[1]}.png")
            ys, xs = np.nonzero(sel)
            box = (max(0, xs.min() - 40), max(0, ys.min() - 40), min(1024, xs.max() + 40), min(1024, ys.max() + 40))
            rows.append((f"{si}-{oname} {mode} ({mae:.1f})", Image.fromarray(res).crop(box).resize((260, 260)),
                         img.crop(box).resize((260, 260)), clean.crop(box).resize((260, 260))))
S = Image.new("RGB", (3 * 270, 290 * len(rows)), (20, 20, 20))
d = ImageDraw.Draw(S)
for i, (lab, r, im, cl) in enumerate(rows):
    for j, t in enumerate((im, r, cl)):
        S.paste(t, (j * 270, i * 290 + 25))
    d.text((5, i * 290 + 6), f"avant | {lab} | vérité", fill=(240, 240, 240))
S.save(rf"{OUT}\bench.png")
