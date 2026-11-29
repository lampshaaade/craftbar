"""The bar's actions: subject, background, text selection, generate, generative fill, generative expand."""
from __future__ import annotations

import random
import uuid
from dataclasses import dataclass, field
from typing import Callable

import numpy as np
from PIL import Image, ImageFilter

from . import prompts, workflows
from .geometry import ExpandPlan, context_rect, expand_mask, feather_px, gen_size, locate_offset, match_error

ROTATED_MSG = "Redressez le cadre pour l'extension générative"
GREY = (128, 128, 128)
Progress = Callable[[float, str], None] | None
Make = Callable[..., Image.Image]  # make(seed, on_progress=None) -> image


@dataclass
class ActionResult:
    ok: bool
    message_fr: str = ""
    session: "VariationSession | None" = None


@dataclass
class VariationSession:
    """Generated variants of one layer; switching swaps the layer in place.

    The document is always found again by layer ids (unique within a PhotoCraft run), never by
    index: tabs may be reordered or closed while a generation runs."""
    pc: object
    anchors: list               # layer ids of the document when the action started
    xy: tuple
    name: str
    mask: Image.Image | None
    make: Make | None = None
    rebuild: Callable[[str], Make] | None = None  # new prompt -> make
    images: list = field(default_factory=list)
    index: int = 0
    layer_id: int | None = None
    doc: int | None = None
    behind: int | None = None   # layer id the result must sit right below (generated background)
    above: int | None = None    # layer id the result must sit right above (harmonised copy)
    # optional last step done only for the variant the user keeps (generated background: the clean
    # plate behind the subject); one entry per image: (finish(image, on_progress) -> image) or None
    finishers: list = field(default_factory=list)

    @property
    def needs_finish(self) -> bool:
        return 0 <= self.index < len(self.finishers) and self.finishers[self.index] is not None

    def finalize(self, on_progress=None, keep_selected: int | None = None):
        """Run the shown variant's last step and swap its layer in place; the user's selected layer
        (keep_selected) is selected again afterwards."""
        if not self.needs_finish or self.layer_id is None:
            return
        i = self.index
        self.images[i] = self.finishers[i](self.images[i], on_progress)
        self.finishers[i] = None
        old = self.layer_id
        doc = self._find_doc()
        self.layer_id = self.pc.place_layer(doc, self.images[i], self.xy, self.name, self.mask, above_layer=old)
        self.pc.delete_layer(doc, old)
        self.pc.run("layer.select", {"layer": keep_selected if keep_selected not in (None, old) else self.layer_id})

    @property
    def count(self):
        return len(self.images)

    def _find_doc(self) -> int:
        ids = ([self.layer_id] if self.layer_id is not None else []) + list(self.anchors)
        doc = self.pc.find_document_by_ids(ids)
        if doc is None:
            raise LookupError("Le document d'origine a été fermé")
        self.doc = doc
        return doc

    def place_first(self):
        self.layer_id = self.pc.place_layer(self._find_doc(), self.images[0], self.xy, self.name, self.mask,
                                            above_layer=self.behind if self.behind is not None else self.above)
        if self.behind is not None:  # copies land above the selected layer: one step down puts it behind
            self.pc.run("layer.arrange.sendBackward", {"layer": self.layer_id})
        self.index = 0
        self.pc.run("layer.select", {"layer": self.layer_id})  # selected: the bar shows its variants

    def show(self, i: int):
        i %= self.count
        if i == self.index and self.layer_id is not None:
            return
        old = self.layer_id
        doc = self._find_doc()
        self.layer_id = self.pc.place_layer(doc, self.images[i], self.xy, self.name, self.mask, above_layer=old)
        if old is not None:
            self.pc.delete_layer(doc, old)
        self.index = i
        self.pc.run("layer.select", {"layer": self.layer_id})


def edge_extend(image: Image.Image, plan: ExpandPlan, blur: int = 24) -> Image.Image:
    """Fill the added area by stretching the old image's border pixels outward, blurred, so the
    sampler's start image shows no hard edge where the old image ends."""
    nw, nh = plan.new_size
    ow, oh = plan.old_size
    ox, oy = plan.offset
    x0, y0, x1, y1 = max(0, ox), max(0, oy), min(nw, ox + ow), min(nh, oy + oh)
    old = np.asarray(image.convert("RGB"))[y0:y1, x0:x1]
    padded = np.pad(old, ((y0, nh - y1), (x0, nw - x1), (0, 0)), mode="edge")
    out = Image.fromarray(padded).filter(ImageFilter.GaussianBlur(blur))
    out.paste(Image.fromarray(old), (x0, y0))
    return out


def _mask_present(img: Image.Image) -> Image.Image | None:
    m = img.convert("L")
    return m if np.asarray(m).max() >= 128 else None


class Actions:
    def __init__(self, pc, comfy, use_native: bool = False):
        self.pc, self.comfy, self.use_native = pc, comfy, use_native
        self.hair_refine = False  # ViTMatte edge pass (menu ⋯): softer fur, but can fade whiskers

    # ---- helpers --------------------------------------------------------------
    def _doc(self):
        st = self.pc.state()
        if st is None:
            raise LookupError("Aucun document ouvert")
        return st

    def _run(self, name, on_progress, **values) -> Image.Image:
        return self.comfy.run(workflows.build(name, **values), on_progress=on_progress)[0]

    @staticmethod
    def _cb(progress: Progress, label: str):
        return (lambda f: progress(f, label)) if progress else None

    def _upload(self, img, kind):
        return self.comfy.upload(img, f"pca_{kind}_{uuid.uuid4().hex[:8]}.png")

    def _subject_mask(self, st, progress, with_image: bool = False):
        """BiRefNet HR-matting at 2048 px (true soft alpha: whiskers, fur), optionally refined by ViTMatte,
        re-fitted to very large images, with stray specks removed and pinholes filled."""
        from .matte import clean_islands, colour_alpha, open_background_gaps, refine_alpha
        img = self.pc.export_composite(st.index)
        wf = "matte_hr_vitmatte" if self.hair_refine else "matte_hr"
        if progress:
            progress(0.0, "Préparation de la mémoire vidéo…")
        # 2048-px matting peaks near 9 GB: on a 10 GB card any cached model makes it spill into shared
        # memory and run 20x slower (80-130 s instead of 4-7 s), so it always starts from an empty card
        self.comfy.make_room(9)
        out = self._run(wf, self._cb(progress, "Analyse du sujet…"), IMAGE=self._upload(img, "src"))
        raw = np.asarray(out.convert("L").resize(img.size, Image.BICUBIC))
        if raw.max() < 128:
            return (None, img) if with_image else None
        if progress:
            progress(0.9, "Affinage des cheveux et du contour…")
        rgb = np.asarray(img.convert("RGB"))
        # on a plain background the colours themselves correct the model's soft edge (smoke between
        # hairs, blurred strands); then specks out, pinholes in solid parts filled
        a = colour_alpha(rgb, refine_alpha(rgb, raw, model_size=2048))
        a = clean_islands(a, img=rgb)
        # last: background seen through jewellery or between fingers (cleaning would refill it)
        m = Image.fromarray(open_background_gaps(rgb, a))
        return (m, img) if with_image else m

    @staticmethod
    def _seeds(n):
        return [random.randrange(2**31) for _ in range(n)]

    def _generate(self, s: VariationSession, n: int, progress: Progress, label: str) -> VariationSession:
        """Add n variants to `s`; the first one is placed as soon as it exists (as Photoshop does).
        A cancel or error once something has been placed keeps what was made."""
        start = s.count
        for k, seed in enumerate(self._seeds(n)):
            lab = f"{label} {k + 1}/{n}"
            if progress:
                progress(0.0, lab)
            try:
                s.images.append(s.make(seed, self._cb(progress, lab)))
                fin = getattr(s.make, "finish", None)
                s.finishers.append((lambda img, cb, f=fin, sd=seed: f(img, sd, cb)) if fin else None)
            except Exception:
                if s.count > start and s.layer_id is not None:
                    break
                raise
            if s.layer_id is None:
                s.place_first()
        return s

    # ---- selection actions ----------------------------------------------------
    def select_subject(self, progress: Progress = None) -> ActionResult:
        st = self._doc()
        if self.use_native:
            self.pc.run("select.subject", {})
            return ActionResult(True, "Sujet sélectionné")
        m = self._subject_mask(st, progress)
        if m is None:
            return ActionResult(False, "Aucun sujet trouvé")
        self.pc.mask_to_selection(st.index, m)
        return ActionResult(True, "Sujet sélectionné")

    def remove_background(self, progress: Progress = None) -> ActionResult:
        st = self._doc()
        if self.use_native:
            self.pc.run("layer.removeBackground", {})
            return ActionResult(True, "Arrière-plan supprimé")
        from .matte import decontaminate
        m, comp = self._subject_mask(st, progress, with_image=True)
        if m is None:
            return ActionResult(False, "Aucun sujet trouvé")
        # Edge pixels still carry the old background's colour: a mask alone keeps that halo. The cut-out
        # is a new layer with decontaminated colours; the original layer is kept, only hidden.
        layer = self.pc.export_layer_rgba(st.index, st.active_layer)
        alpha = np.minimum(np.asarray(m), np.asarray(layer.getchannel("A")))
        pixels = decontaminate(np.asarray(comp), alpha)
        lid = self.pc.place_layer(st.index, Image.fromarray(pixels), (0, 0), "Sujet détouré",
                                  Image.fromarray(alpha), above_layer=st.active_layer)
        self.pc.run("layer.setProps", {"layer": st.active_layer, "visible": False})
        self.pc.run("layer.select", {"layer": lid})
        return ActionResult(True, "Arrière-plan supprimé (calque « Sujet détouré », original masqué)")

    def select_by_text(self, text: str, progress: Progress = None) -> ActionResult:
        st = self._doc()
        if not text.strip():
            return ActionResult(False, "Décrivez l'objet à sélectionner")
        img = self.pc.export_composite(st.index)
        out = self._run("sam3_mask", self._cb(progress, "Recherche de l'objet…"),
                        IMAGE=self._upload(img, "src"), PROMPT=text.strip())
        m = _mask_present(out.resize(img.size))
        if m is None:
            return ActionResult(False, "Aucun objet trouvé")
        self.pc.mask_to_selection(st.index, m)
        return ActionResult(True, "Objet sélectionné")

    # ---- generation -------------------------------------------------------------
    def generate_image(self, text: str, n: int = 3, progress: Progress = None) -> ActionResult:
        st = self._doc()
        if not text.strip():
            return ActionResult(False, "Décrivez l'image à générer")
        gw, gh = gen_size(st.width, st.height)

        def rebuild(prompt_text):
            def make(seed, on_progress=None):
                out = self._run("qwen_t2i", on_progress, PROMPT=prompts.generate_prompt(prompt_text),
                                SEED=seed, W=gw, H=gh)
                return out.convert("RGB").resize((st.width, st.height), Image.LANCZOS)
            return make

        s = VariationSession(self.pc, list(st.layer_ids), (0, 0), "Image générée", None,
                             make=rebuild(text), rebuild=rebuild)
        return ActionResult(True, "", self._generate(s, n, progress, "Génération"))

    def _inpaint(self, image: Image.Image, mask: Image.Image, prompt_fn: Callable[[str], str],
                 ref_image: Image.Image | None = None, workflow: str = "qwen_fill",
                 **extra) -> Callable[[str], Make]:
        """Returns rebuild(text) -> make(seed, on_progress) -> image of image.size, generated in `mask`.

        The reference the model reads is `image` with the masked area painted grey (fill), or
        `ref_image` when given (expand: the old image alone, since Qwen tends to copy an empty area
        of its reference back unchanged)."""
        gw, gh = gen_size(*image.size)
        small, msmall = image.resize((gw, gh), Image.LANCZOS), mask.resize((gw, gh), Image.BILINEAR)
        if ref_image is not None:
            ref = ref_image.convert("RGB").resize(gen_size(*ref_image.size), Image.LANCZOS)
        else:
            ref = small.copy()
            ref.paste(GREY, mask=msmall.point(lambda v: 255 if v >= 128 else 0))
        up_img, up_ref, up_mask = self._upload(small, "img"), self._upload(ref, "ref"), self._upload(msmall, "mask")

        def rebuild(text):
            def make(seed, on_progress=None):
                out = self._run(workflow, on_progress, IMAGE=up_img, REF=up_ref, MASK=up_mask,
                                PROMPT=prompt_fn(text), SEED=seed, **extra)
                return out.convert("RGB").resize(image.size, Image.LANCZOS)
            return make

        return rebuild

    def generative_fill(self, text: str, n: int = 3, progress: Progress = None) -> ActionResult:
        st = self._doc()
        if not st.has_selection or not st.selection_bounds:
            return ActionResult(False, "Faites d'abord une sélection")
        x, y, w, h = context_rect(st.selection_bounds, (st.width, st.height))
        crop = (x, y, w, h)
        image = self.pc.export_composite(st.index, crop=crop)
        sel = self.pc.export_selection_mask(st.index, crop=crop)
        f = feather_px(st.selection_bounds)
        dil = sel.filter(ImageFilter.MaxFilter(2 * (f // 2) + 1))
        soft = np.asarray(dil.filter(ImageFilter.GaussianBlur(f / 2)), dtype=np.float32)
        layer_mask = Image.fromarray(np.where(np.asarray(dil) > 0, soft, 0).clip(0, 255).astype(np.uint8))
        rebuild = self._inpaint(image, sel, prompts.fill_prompt)
        s = VariationSession(self.pc, list(st.layer_ids), (x, y), text.strip() or "Remplissage génératif",
                             layer_mask, make=rebuild(text), rebuild=rebuild)
        return ActionResult(True, "", self._generate(s, n, progress, "Remplissage"))

    def _clear_subject(self, image: Image.Image, hole: Image.Image, text: str, seed: int,
                       on_progress=None) -> Image.Image:
        """`image` with the `hole` (where the subject stood) filled with background by a second Qwen
        pass that sees the new background around it (LaMa turns a hole this big into grey mush)."""
        # the model is shown a plain rectangle, not the subject's silhouette: a person-shaped hole makes
        # it draw a person again whatever the prompt says; only the hole itself is kept afterwards
        box = hole.getbbox()
        if box is None:
            return image.convert("RGB")
        pad = round(0.04 * max(image.size))
        x0, y0 = max(0, box[0] - pad), max(0, box[1] - pad)
        x1, y1 = min(image.width, box[2] + pad), min(image.height, box[3] + pad)
        rect = Image.new("L", image.size, 0)
        rect.paste(255, (x0, y0, x1, y1))
        fill = self._inpaint(image, rect, prompts.plate_prompt)
        filled = fill(text)(seed, on_progress)
        # the whole rectangle is kept: inside it the new pass is consistent with itself, and the model
        # joins it to the scene at the rectangle's edge (a silhouette-shaped paste shows a tone seam);
        # a soft border inside the rectangle hides the join
        w, h = image.size
        f = max(2, round(0.015 * max(w, h)))
        inner = rect.filter(ImageFilter.MinFilter(2 * f + 1))
        soft = inner.filter(ImageFilter.GaussianBlur(f / 2))
        out = image.convert("RGB").copy()
        out.paste(filled, mask=soft)
        return out

    def generate_background(self, text: str, n: int = 3, progress: Progress = None) -> ActionResult:
        """A new background behind the active, cut-out layer (its transparency or mask defines the subject)."""
        st = self._doc()
        if not text.strip():
            return ActionResult(False, "Décrivez l'arrière-plan à générer")
        subject = self.pc.export_layer_rgba(st.index, st.active_layer)
        alpha = subject.getchannel("A")
        a = np.asarray(alpha)
        if a.min() >= 250 or a.max() < 128:  # fully opaque (not cut out) or empty
            return ActionResult(False, "Sélectionnez le calque détouré")
        # generate everywhere but the subject's solid core, so the new background also runs
        # under the semi-transparent edges (hair, fur) instead of leaving a halo
        e = max(2, round(0.004 * max(subject.size)))
        core = alpha.point(lambda v: 255 if v >= 250 else 0).filter(ImageFilter.MinFilter(2 * e + 1))
        gen_mask = core.point(lambda v: 255 - v)
        on_grey = Image.new("RGB", subject.size, GREY)
        on_grey.paste(subject.convert("RGB"), mask=alpha)
        qwen = self._inpaint(on_grey, gen_mask, prompts.background_prompt)
        # the subject's core is not regenerated (it guides the composition): it is then filled with
        # background so the layer holds the background alone (a clean plate behind the cut-out)
        # everything the subject covers, faint hair included (the first pass leaves strands there)
        hole = alpha.point(lambda v: 255 if v > 5 else 0).filter(ImageFilter.MaxFilter(2 * (2 * e) + 1))

        def rebuild(t):
            # variants are browsed with the subject on top, which hides its own area: the clean plate
            # (second pass) is only made for the variant kept (VariationSession.finalize)
            make = qwen(t)
            make.finish = lambda img, seed, cb: self._clear_subject(img, hole, t, seed, cb)
            return make
        s = VariationSession(self.pc, list(st.layer_ids), (0, 0), f"Arrière-plan : {text.strip()}", None,
                             make=rebuild(text), rebuild=rebuild, behind=st.active_layer)
        return ActionResult(True, "", self._generate(s, n, progress, "Arrière-plan"))

    # ---- object removal ------------------------------------------------------------------
    LAMA_MAX = 1024  # LaMa works best around this size; larger crops are reduced, then grain-matched

    @staticmethod
    def _steps(progress: Progress, total: int):
        """step(i, label): 'Étape i/total · label', the bar filled to (i-1)/total (steps with no
        percentage of their own still show where the work is)."""
        def step(i, label):
            if progress:
                progress((i - 1) / total, f"Étape {i}/{total} · {label}")
        return step

    def _remove_core(self, image: Image.Image, sel_full: np.ndarray, progress: Progress = None):
        """(result RGB array, erased pixels, 'objet' | 'sélection', scale used for LaMa) for one crop."""
        import json

        from .remove import (_grow, choose_erase, effect_region, erase_mask, grain_match, membrane_fill,
                             prompt_points, surround_is_smooth, tone_match)
        w, h = image.size
        step = self._steps(progress, 5)
        k = min(1.0, self.LAMA_MAX / max(w, h))
        size = (max(16, round(w * k)), max(16, round(h * k)))
        small = image.resize(size, Image.LANCZOS)
        sel = np.asarray(Image.fromarray((sel_full * 255).astype(np.uint8)).resize(size, Image.NEAREST)) > 127
        up = self._upload(small, "rm")

        step(2, "Recherche de l'objet…")
        pos, neg = prompt_points(sel)
        candidates = []
        for negs in ([], neg):  # centre point alone first; with rim points only if needed
            out = self._run("sam3_points", None, IMAGE=up,
                            POS=json.dumps(pos), NEG=json.dumps(negs))
            candidates.append(np.asarray(out.convert("L").resize(size)) > 127)
            if choose_erase(sel, candidates[-1:])[1] == "objet":
                break
        erase_small, used = choose_erase(sel, candidates)
        step(3, "Ombres, halos et reflets…")
        if used == "objet":
            # the object alone leaves what it casts behind (shadow, glow, flare, reflection): a first fill of
            # the whole selection shows the bare surface; what differs from it, attached to the object, goes too
            obj = next(o for o in candidates if erase_mask(sel, o)[1] == "objet") & _grow(sel, 2)
            first = self._run("lama_inpaint", None, IMAGE=up,
                              MASK=self._upload(Image.fromarray((sel * 255).astype(np.uint8)), "rmsel"))
            effects = effect_region(np.asarray(small), np.asarray(first.convert("RGB").resize(size)), sel, obj)
            if effects.any():
                d = max(6, round(0.15 * np.sqrt(obj.sum() / np.pi)))
                erase_small = _grow(obj | effects, d) & _grow(sel, d)

        mask_small = Image.fromarray((erase_small * 255).astype(np.uint8))
        step(4, "Effacement…")
        lama = self._run("lama_inpaint", None, IMAGE=up,
                         MASK=self._upload(mask_small, "rmmask"))
        filled = lama.convert("RGB").resize(image.size, Image.LANCZOS)
        erase = np.asarray(mask_small.resize(image.size, Image.BILINEAR)) > 127
        step(5, "Raccord de teinte et grain…")
        base = np.asarray(image)
        result = np.where(erase[..., None], np.asarray(filled), base)
        # plain surroundings (ceiling, wall): rebuild the smooth colour from the border, which removes the
        # colour blob LaMa leaves in big holes; with structures around keep LaMa's colours, border-corrected
        if surround_is_smooth(base, erase):  # LaMa's "detail" on a plain surface is mostly its stripes
            finish = lambda r, o, m: membrane_fill(r, o, m, detail=0.2)  # noqa: E731
        else:
            finish = tone_match
        result = grain_match(finish(result, base, erase), base, erase)

        return result, erase, used, k

    def remove_object(self, n: int = 3, progress: Progress = None) -> ActionResult:
        """Photoshop-style Remove from a rough selection: SAM finds the object inside it (centre point,
        then rim points as background), LaMa erases it from its surroundings (no invented content),
        grain is matched, and the result is a masked layer. More versions come from Qwen on demand."""
        st = self._doc()
        if not st.has_selection or not st.selection_bounds:
            return ActionResult(False, "Faites d'abord une sélection grossière autour de l'objet")
        self._steps(progress, 5)(1, "Lecture de l'image…")
        x, y, w, h = context_rect(st.selection_bounds, (st.width, st.height))
        crop = (x, y, w, h)
        image = self.pc.export_composite(st.index, crop=crop).convert("RGB")
        sel_full = np.asarray(self.pc.export_selection_mask(st.index, crop=crop)) > 127
        if not sel_full.any():
            return ActionResult(False, "La sélection est vide")
        result, erase, used, k = self._remove_core(image, sel_full, progress)
        soft = Image.fromarray((erase * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(max(1.5, 1.5 / k)))

        # More versions: Qwen reworks the LaMa result (light partial denoise) instead of filling from an
        # empty area, which tends to paint a ghost of the object's silhouette
        from .remove import grain_match, tone_match
        cleaned = Image.fromarray(result)
        raw = self._inpaint(cleaned, Image.fromarray((erase * 255).astype(np.uint8)), prompts.fill_prompt,
                            ref_image=cleaned, workflow="qwen_refine", SIGMAS=self._refine_sigmas(0.55))
        base = np.asarray(image)

        def rebuild(text):  # each Qwen version gets the same seam treatment as the LaMa result
            mk = raw(text)

            def make(seed, on_progress=None):
                arr = np.where(erase[..., None], np.asarray(mk(seed, on_progress).convert("RGB")), base)
                return Image.fromarray(grain_match(tone_match(arr, base, erase), base, erase))
            return make
        s = VariationSession(self.pc, list(st.layer_ids), (x, y), "Objet supprimé", soft,
                             make=rebuild(""), rebuild=rebuild)
        s.images = [Image.fromarray(result)]
        s.place_first()
        what = "l'objet détecté" if used == "objet" else "toute la sélection (aucun objet net détecté)"
        return ActionResult(True, f"Supprimé : {what}", s)

    # ---- colour harmonisation ------------------------------------------------------------
    # Turbo schedule tail used for a light rework (img2img): more steps = stronger change.
    _SIG = [1.0, 0.978453, 0.95418, 0.926626, 0.89508, 0.845148, 0.704534, 0.414568, 0.0]

    @classmethod
    def _refine_sigmas(cls, strength: float) -> str:
        steps = int(round(2 + 4 * min(max(strength, 0.0), 1.0)))  # 2..6 steps, never the full 8
        return ", ".join(f"{v:g}" for v in cls._SIG[-(steps + 1):])

    def harmonize(self, direction: str = "subject", density: bool = True, definition: bool = True, wb: bool = True,
                  saturation: bool = True, strength: float = 0.7, use_ai: bool = False, n: int = 3,
                  progress: Progress = None, output: str = "layers") -> ActionResult:
        """Match the colours of the cut-out active layer and the layer right below it.
        direction 'subject' adjusts the subject to the background, 'background' the reverse.
        output 'layers': editable adjustment layers (Curves, Color Balance, Hue/Saturation) clipped to
        the adjusted layer; 'pixels': a new baked layer above it. Nothing is changed in place."""
        from .color import transfer
        st = self._doc()
        aspects = [k for k, on in (("density", density), ("definition", definition), ("wb", wb),
                                   ("saturation", saturation)) if on]
        if not aspects and not use_ai:
            return ActionResult(False, "Cochez au moins un réglage (densité, définition, balance des blancs…)")
        subj_id = st.active_layer
        bg_id = self.pc.layer_below(st.index, subj_id)
        if bg_id is None:
            return ActionResult(False, "Il faut un calque de fond sous le sujet")
        subj = self.pc.export_layer_rgba(st.index, subj_id)
        alpha = subj.getchannel("A")
        a = np.asarray(alpha)
        if a.min() >= 250 or a.max() < 128:
            return ActionResult(False, "Sélectionnez le calque détouré")
        bg = self.pc.export_layer_rgba(st.index, bg_id)
        ba = np.asarray(bg.getchannel("A"))
        subj_core = a >= 200
        bg_area = (ba >= 200) & (a < 128)  # background measured where the subject does not cover it
        subj_rgb, bg_rgb = np.asarray(subj.convert("RGB")), np.asarray(bg.convert("RGB"))

        if use_ai:
            comp = self.pc.export_composite(st.index)
            if direction == "subject":
                mask, name, above, layer_mask = alpha, "Sujet harmonisé (IA)", subj_id, alpha
            else:
                core = alpha.point(lambda v: 255 if v >= 250 else 0).filter(ImageFilter.MinFilter(5))
                mask, name, above, layer_mask = core.point(lambda v: 255 - v), "Fond harmonisé (IA)", bg_id, None
            sigmas = self._refine_sigmas(strength)
            rebuild = self._inpaint(comp, mask, lambda _t: prompts.harmonize_prompt(direction, aspects),
                                    ref_image=comp, workflow="qwen_refine", SIGMAS=sigmas)
            s = VariationSession(self.pc, list(st.layer_ids), (0, 0), name, layer_mask, make=rebuild(""),
                                 rebuild=rebuild, above=above)
            return ActionResult(True, "", self._generate(s, n, progress, "Harmonisation"))

        if output == "layers":
            from . import adjust
            target, tmask, rmask = (subj_id, subj_core, bg_area) if direction == "subject" \
                else (bg_id, bg_area, subj_core)
            if progress:
                progress(0.0, "Réglages en cours…")
            created = adjust.harmonize_with_layers(self.pc, st.index, target, tmask, rmask, density=density,
                                                   definition=definition, wb=wb, saturation=saturation,
                                                   strength=strength)
            return ActionResult(True, f"{len(created)} calques de réglage créés (modifiables)")

        from .color import NATURAL
        opts = dict(density=density, definition=definition, wb=wb, saturation=saturation, **NATURAL)
        try:
            if direction == "subject":
                out = transfer(subj_rgb, a > 0, bg_rgb, bg_area, strength=strength, **opts)
                name, above, layer_mask = "Sujet harmonisé", subj_id, alpha
            else:
                out = transfer(bg_rgb, ba > 0, subj_rgb, subj_core, strength=strength, **opts)
                name, above = "Fond harmonisé", bg_id
                layer_mask = bg.getchannel("A") if ba.min() < 250 else None
        except ValueError:
            return ActionResult(False, "Pas assez de pixels pour comparer le sujet et le fond")
        s = VariationSession(self.pc, list(st.layer_ids), (0, 0), name, layer_mask, above=above)
        s.images = [Image.fromarray(out)]
        s.place_first()
        return ActionResult(True, "", s)

    # ---- expansion -------------------------------------------------------------------
    def _grow_canvas(self, plan: ExpandPlan):
        nw, nh = plan.new_size
        ox, oy = plan.offset
        self.pc.run("layer.new.layerFromBackground", {"ifPresent": True, "select": False})
        # right/bottom first (anchored top-left), then left/top (anchored bottom-right);
        # a negative offset (frame cutting into the image) crops that side instead.
        self.pc.run("image.canvasSize", {"width": nw - ox, "height": nh - oy, "anchor": "topLeft",
                                         "extensionColor": "transparent"})
        self.pc.run("image.canvasSize", {"width": nw, "height": nh, "anchor": "bottomRight",
                                         "extensionColor": "transparent"})

    def _commit_crop_plan(self, st) -> "tuple[ExpandPlan, Image.Image] | str | None":
        """Commit the pending crop and work out where the old image went. On anything but a
        usable expansion the crop is undone: ROTATED_MSG, or None when nothing was added."""
        old_size = (st.width, st.height)
        self.pc.commit_crop()
        try:
            new_img = self.pc.export_composite(st.index)
            self.pc.run("edit.undo", {})
            old_img = self.pc.export_composite(st.index)
            self.pc.run("edit.redo", {})
        except Exception:
            self._undo_to(st.index, self.pc.history_len(st.index) - 1)
            raise
        try:
            ox, oy = locate_offset(old_img, new_img)
        except ValueError:
            self.pc.run("edit.undo", {})
            return ROTATED_MSG
        if match_error(old_img, new_img, (ox, oy)) > 6:  # a turned frame: the old image was resampled
            self.pc.run("edit.undo", {})
            return ROTATED_MSG
        nw, nh = new_img.size
        ow, oh = old_size
        if ox <= 0 and oy <= 0 and ox + ow >= nw and oy + oh >= nh:  # a plain crop: nothing was added
            self.pc.run("edit.undo", {})
            return None
        return ExpandPlan(old_size, (nw, nh), (ox, oy)), old_img

    def _undo_to(self, doc, h0):
        try:
            self.pc.run("document.activate", {"document": doc})
            while self.pc.history_len(doc) > h0:
                self.pc.run("edit.undo", {})
        except Exception:
            pass

    def generative_expand(self, text: str, n: int = 3, plan: ExpandPlan | None = None, from_crop: bool = False,
                          progress: Progress = None, preset: str | None = None) -> ActionResult:
        st = self._doc()
        if from_crop and abs(st.crop_angle or 0.0) > 1e-3:
            return ActionResult(False, ROTATED_MSG)
        if preset is not None:  # built here, from this very document (not from a stale poll)
            from .geometry import expand_preset
            plan = expand_preset((st.width, st.height), preset)
        if from_crop:
            h0 = None  # read after the commit: PhotoCraft refuses document commands while a crop is pending
            # PhotoCraft does not report the pending frame: commit it (as Done would), then find
            # where the old image landed by peeking at it through undo/redo.
            got = self._commit_crop_plan(st)
            if got is None:
                return ActionResult(False, "Agrandissez le cadre au-delà de l'image")
            if got == ROTATED_MSG:
                return ActionResult(False, ROTATED_MSG)
            plan, old_img = got
            h0 = self.pc.history_len(st.index) - 1  # rolling back undoes the committed crop too
        elif plan is None or plan.new_size == plan.old_size:
            return ActionResult(False, "Rien à étendre")
        else:
            h0 = self.pc.history_len(st.index)
            self.pc.run("document.activate", {"document": st.index})
            old_img = self.pc.export_composite(st.index)
            self._grow_canvas(plan)
        try:
            return self._expand_generate(st, plan, old_img, text, n, progress)
        except Exception:
            self._undo_to(st.index, h0)  # no grown, empty canvas left behind
            raise

    def _expand_generate(self, st, plan, old_img, text, n, progress) -> ActionResult:
        image = self.pc.export_composite(st.index)
        if image.size != plan.new_size:
            image = image.resize(plan.new_size)
        image = edge_extend(image, plan)
        # The sampler regenerates 48 px into the old image with a soft edge (a hard noise-mask edge
        # leaves a visible line); the layer fades back to the original pixels well before that edge.
        mask = Image.fromarray(expand_mask(plan, overlap=48)).filter(ImageFilter.GaussianBlur(8))
        rebuild = self._inpaint(image, mask, prompts.expand_prompt, ref_image=old_img)
        ramp = Image.fromarray(expand_mask(plan, overlap=24)).filter(ImageFilter.GaussianBlur(8))
        layer_mask = Image.fromarray(np.maximum(np.asarray(ramp), expand_mask(plan, overlap=0)))
        s = VariationSession(self.pc, list(st.layer_ids), (0, 0), "Extension générative", layer_mask,
                             make=rebuild(text), rebuild=rebuild)
        return ActionResult(True, "", self._generate(s, n, progress, "Extension"))

    def more(self, session: VariationSession, n: int, progress: Progress = None, text: str | None = None):
        """More variants of the same layer; with `text`, generated from that new prompt."""
        if text is not None and session.rebuild:
            session.make = session.rebuild(text)
        before = session.count
        self._generate(session, n, progress, "Variante")
        if session.count > before:
            session.show(before)
