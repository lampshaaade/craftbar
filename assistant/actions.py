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


@dataclass
class ActionResult:
    ok: bool
    message_fr: str = ""
    session: "VariationSession | None" = None


@dataclass
class VariationSession:
    """Generated variants of one layer; switching swaps the layer in place."""
    pc: object
    doc: int
    xy: tuple
    name: str
    mask: Image.Image | None
    images: list = field(default_factory=list)
    index: int = 0
    layer_id: int | None = None
    make: Callable[[int], Image.Image] | None = None  # seed -> image (for "more")

    @property
    def count(self):
        return len(self.images)

    def place_first(self):
        self.layer_id = self.pc.place_layer(self.doc, self.images[0], self.xy, self.name, self.mask)
        self.index = 0

    def show(self, i: int):
        i %= self.count
        if i == self.index and self.layer_id is not None:
            return
        old = self.layer_id
        self.doc = self.pc.find_document(old) if old is not None else self.doc
        self.layer_id = self.pc.place_layer(self.doc, self.images[i], self.xy, self.name, self.mask, above_layer=old)
        if old is not None:
            self.pc.delete_layer(self.doc, old)
        self.index = i


def edge_extend(image: Image.Image, plan: ExpandPlan, blur: int = 24) -> Image.Image:
    """Fill the added area by stretching the old image's border pixels outward, blurred, so neither the
    sampler's start image nor the model's reference shows a hard edge where the old image ends."""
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

    # ---- helpers --------------------------------------------------------------
    def _doc(self):
        st = self.pc.state()
        if st is None:
            raise LookupError("Aucun document ouvert")
        return st

    def _run(self, name, progress: Progress, label: str, **values) -> Image.Image:
        cb = (lambda f: progress(f, label)) if progress else None
        return self.comfy.run(workflows.build(name, **values), on_progress=cb)[0]

    def _upload(self, img, kind):
        return self.comfy.upload(img, f"pca_{kind}_{uuid.uuid4().hex[:8]}.png")

    def _subject_mask(self, st, progress) -> Image.Image | None:
        img = self.pc.export_composite(st.index)
        out = self._run("birefnet_mask", progress, "Analyse du sujet…", IMAGE=self._upload(img, "src"))
        return _mask_present(out.resize(img.size))

    @staticmethod
    def _seeds(n):
        return [random.randrange(2**31) for _ in range(n)]

    def _variants(self, n, make, progress, label):
        images = []
        for k, seed in enumerate(self._seeds(n)):
            if progress:
                progress(0.0, f"{label} {k + 1}/{n}")
            images.append(make(seed))
        return images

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
        m = self._subject_mask(st, progress)
        if m is None:
            return ActionResult(False, "Aucun sujet trouvé")
        self.pc.mask_to_selection(st.index, m)
        self.pc.reveal_selection_as_mask(st.index, st.active_layer)
        if self.pc.state().has_selection:  # revealSelection may already consume it
            self.pc.run("select.deselect", {})
        return ActionResult(True, "Arrière-plan supprimé")

    def select_by_text(self, text: str, progress: Progress = None) -> ActionResult:
        st = self._doc()
        if not text.strip():
            return ActionResult(False, "Décrivez l'objet à sélectionner")
        img = self.pc.export_composite(st.index)
        out = self._run("sam3_mask", progress, "Recherche de l'objet…", IMAGE=self._upload(img, "src"),
                        PROMPT=text.strip())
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

        def make(seed):
            out = self._run("qwen_t2i", progress, "Génération…", PROMPT=prompts.generate_prompt(text),
                            SEED=seed, W=gw, H=gh)
            return out.convert("RGB").resize((st.width, st.height), Image.LANCZOS)

        s = VariationSession(self.pc, st.index, (0, 0), "Image générée", None, make=make)
        s.images = self._variants(n, make, progress, "Génération")
        s.place_first()
        return ActionResult(True, "", s)

    def _inpaint(self, image: Image.Image, mask: Image.Image, prompt: str, progress, label,
                 ref_image: Image.Image | None = None):
        """Returns make(seed) -> image of image.size, generated inside `mask`.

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

        def make(seed):
            out = self._run("qwen_fill", progress, label, IMAGE=up_img, REF=up_ref, MASK=up_mask,
                            PROMPT=prompt, SEED=seed)
            return out.convert("RGB").resize(image.size, Image.LANCZOS)

        return make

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
        make = self._inpaint(image, sel, prompts.fill_prompt(text), progress, "Remplissage génératif…")
        s = VariationSession(self.pc, st.index, (x, y), text.strip() or "Remplissage génératif", layer_mask, make=make)
        s.images = self._variants(n, make, progress, "Remplissage")
        s.place_first()
        return ActionResult(True, "", s)

    def _grow_canvas(self, plan: ExpandPlan):
        nw, nh = plan.new_size
        ow, oh = plan.old_size
        ox, oy = plan.offset
        self.pc.run("layer.new.layerFromBackground", {"ifPresent": True, "select": False})
        # right/bottom first (anchored top-left), then left/top (anchored bottom-right);
        # a negative offset (frame cutting into the image) crops that side instead.
        self.pc.run("image.canvasSize", {"width": nw - ox, "height": nh - oy, "anchor": "topLeft",
                                         "extensionColor": "transparent"})
        self.pc.run("image.canvasSize", {"width": nw, "height": nh, "anchor": "bottomRight",
                                         "extensionColor": "transparent"})

    def _commit_crop_plan(self, st) -> "tuple[ExpandPlan, Image.Image] | str | None":
        old_size = (st.width, st.height)
        self.pc.commit_crop()
        new_img = self.pc.export_composite(st.index)
        self.pc.run("edit.undo", {})
        old_img = self.pc.export_composite(st.index)
        self.pc.run("edit.redo", {})
        ox, oy = locate_offset(old_img, new_img)
        if match_error(old_img, new_img, (ox, oy)) > 6:  # a turned frame: the old image was resampled
            self.pc.run("edit.undo", {})
            return ROTATED_MSG
        nw, nh = new_img.size
        ow, oh = old_size
        if ox <= 0 and oy <= 0 and ox + ow >= nw and oy + oh >= nh:  # a plain crop: nothing was added
            self.pc.run("edit.undo", {})
            return None
        return ExpandPlan(old_size, (nw, nh), (ox, oy)), old_img

    def generative_expand(self, text: str, n: int = 3, plan: ExpandPlan | None = None, from_crop: bool = False,
                          progress: Progress = None) -> ActionResult:
        st = self._doc()
        if from_crop and abs(st.crop_angle or 0.0) > 1e-3:
            return ActionResult(False, ROTATED_MSG)
        if from_crop:
            # PhotoCraft does not report the pending frame: commit it (as Done would), then find
            # where the old image landed by peeking at it through undo/redo.
            got = self._commit_crop_plan(st)
            if got is None:
                return ActionResult(False, "Agrandissez le cadre au-delà de l'image")
            if got == ROTATED_MSG:
                return ActionResult(False, ROTATED_MSG)
            plan, old_img = got
        elif plan is None or plan.new_size == plan.old_size:
            return ActionResult(False, "Rien à étendre")
        else:
            self.pc.run("document.activate", {"document": st.index})
            old_img = self.pc.export_composite(st.index)
            self._grow_canvas(plan)
        image = self.pc.export_composite(st.index)
        if image.size != plan.new_size:
            image = image.resize(plan.new_size)
        image = edge_extend(image, plan)
        # The sampler regenerates 48 px into the old image with a soft edge (a hard noise-mask edge
        # leaves a visible line); the layer fades back to the original pixels well before that edge.
        mask = Image.fromarray(expand_mask(plan, overlap=48)).filter(ImageFilter.GaussianBlur(8))
        make = self._inpaint(image, mask, prompts.expand_prompt(text), progress, "Extension générative…",
                             ref_image=old_img)
        ramp = Image.fromarray(expand_mask(plan, overlap=24)).filter(ImageFilter.GaussianBlur(8))
        layer_mask = Image.fromarray(np.maximum(np.asarray(ramp), expand_mask(plan, overlap=0)))
        s = VariationSession(self.pc, st.index, (0, 0), "Extension générative", layer_mask, make=make)
        s.images = self._variants(n, make, progress, "Extension")
        s.place_first()
        return ActionResult(True, "", s)

    def more(self, session: VariationSession, n: int, progress: Progress = None):
        session.images += self._variants(n, session.make, progress, "Variante")
        session.show(session.count - n)
