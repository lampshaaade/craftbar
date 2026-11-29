import numpy as np
import pytest
from PIL import Image, ImageDraw

from assistant.actions import Actions, ROTATED_MSG
from assistant.geometry import ExpandPlan, context_rect
from assistant.pc import DocState


def _state(**kw):
    base = dict(index=0, width=1000, height=800, has_selection=False, selection_bounds=None, active_layer=1,
                layer_ids=[1], canvas_area=None, image_rect=None, foreground=True, tool=None, crop_rect=None,
                crop_angle=0.0, task_bar_rect=None)
    base.update(kw)
    return DocState(**base)


class FakePC:
    def __init__(self, st, sel_mask=None):
        self.st = st
        self.sel_mask = sel_mask
        self.calls = []
        self.next_id = 100

    def state(self):
        return self.st

    def export_composite(self, doc, crop=None):
        self.calls.append(("export_composite", doc, crop))
        w, h = (crop[2], crop[3]) if crop else (self.st.width, self.st.height)
        return Image.new("RGB", (w, h), (10, 20, 30))

    def export_selection_mask(self, doc, crop=None):
        self.calls.append(("export_selection_mask", doc, crop))
        m = self.sel_mask or Image.new("L", (self.st.width, self.st.height), 255)
        if crop:
            x, y, w, h = crop
            m = m.crop((x, y, x + w, y + h))
        return m

    def place_layer(self, doc, image, xy, name, mask=None, above_layer=None):
        self.next_id += 1
        self.calls.append(("place_layer", doc, image.size, tuple(xy), name, mask, above_layer))
        return self.next_id

    def delete_layer(self, doc, layer_id):
        self.calls.append(("delete_layer", doc, layer_id))

    def mask_to_selection(self, doc, mask, xy=(0, 0)):
        self.calls.append(("mask_to_selection", doc, mask.size))
        self.st.has_selection = True

    def reveal_selection_as_mask(self, doc, layer_id):
        self.calls.append(("reveal", doc, layer_id))

    def run(self, command, params=None):
        self.calls.append(("run", command, params))
        return {}

    def cancel_crop(self):
        self.calls.append(("cancel_crop",))

    def find_document(self, layer_id):
        return 0

    def find_document_by_ids(self, ids):
        return 0

    def history_len(self, doc):
        return 1

    def names(self):
        return [c[0] if c[0] != "run" else c[1] for c in self.calls]


class FakeComfy:
    def make_room(self, gb):
        self.made_room = gb

    def __init__(self, mask_value=255):
        self.mask_value = mask_value
        self.prompts = []

    def ensure_running(self):
        pass

    def upload(self, img, name):
        return name

    def run(self, prompt, on_progress=None):
        self.prompts.append(prompt)
        kinds = {n["class_type"] for n in prompt.values()}
        if kinds & {"RemoveBackground", "BarreIA_RemoveBackgroundHR", "SAM3_Detect"}:
            return [Image.new("RGB", (1000, 800), (self.mask_value,) * 3)]
        lat = next((n for n in prompt.values() if n["class_type"] == "EmptyLatentImage"), None)
        size = (lat["inputs"]["width"], lat["inputs"]["height"]) if lat else (512, 512)
        return [Image.new("RGB", size, (200, 100, 50))]

    def interrupt(self):
        pass


def test_empty_mask_reports_not_found():
    pc = FakePC(_state())
    a = Actions(pc, FakeComfy(mask_value=0))
    r = a.select_subject()
    assert not r.ok and r.message_fr == "Aucun sujet trouvé"
    assert "mask_to_selection" not in pc.names() and "place_layer" not in pc.names()


def test_select_subject_makes_selection():
    pc = FakePC(_state())
    r = Actions(pc, FakeComfy()).select_subject()
    assert r.ok and "mask_to_selection" in pc.names()


class SpeckComfy(FakeComfy):
    """BiRefNet answer: a subject disc plus a speck of old background far from it."""

    def run(self, prompt, on_progress=None):
        self.prompts.append(prompt)
        from PIL import ImageDraw
        m = Image.new("RGB", (1000, 800), (0, 0, 0))
        d = ImageDraw.Draw(m)
        d.ellipse((300, 200, 700, 600), fill=(255, 255, 255))
        d.rectangle((20, 20, 28, 28), fill=(255, 255, 255))
        return [m]


class LayerPC(FakePC):
    def export_layer_rgba(self, doc, layer_id):
        self.calls.append(("export_layer_rgba", doc, layer_id))
        return Image.new("RGBA", (self.st.width, self.st.height), (10, 20, 30, 255))


def test_remove_background_makes_a_clean_cutout_layer_and_hides_the_original():
    pc = LayerPC(_state(active_layer=7))
    r = Actions(pc, SpeckComfy()).remove_background()
    assert r.ok
    p = [c for c in pc.calls if c[0] == "place_layer"][0]
    assert p[4] == "Sujet détouré" and p[6] == 7 and p[3] == (0, 0)       # new layer right above the original
    mask = np.asarray(p[5])
    assert mask[400, 500] >= 250 and mask[24, 24] == 0                     # speck of old background removed
    assert ("run", "layer.setProps", {"layer": 7, "visible": False}) in pc.calls   # original kept, hidden
    assert "reveal" not in pc.names()


def test_generate_image_layer_covers_canvas():
    pc = FakePC(_state())
    r = Actions(pc, FakeComfy()).generate_image("a lighthouse", n=2)
    placed = [c for c in pc.calls if c[0] == "place_layer"]
    assert len(placed) == 1 and placed[0][2] == (1000, 800) and placed[0][3] == (0, 0)
    assert placed[0][4] == "Image générée"
    assert r.session.count == 2


def test_fill_places_at_crop_offset():
    sel = Image.new("L", (1000, 800), 0)
    sel.paste(255, (400, 300, 600, 400))
    pc = FakePC(_state(has_selection=True, selection_bounds=(400, 300, 600, 400)), sel_mask=sel)
    r = Actions(pc, FakeComfy()).generative_fill("un voilier", n=1)
    placed = [c for c in pc.calls if c[0] == "place_layer"][0]
    # context pad = max(128, 100) = 128 -> crop (272, 172, 456, 356)
    assert placed[3] == (272, 172)
    assert placed[2] == (456, 356)
    assert placed[4] == "un voilier"
    mask = np.asarray(placed[5])
    assert mask.shape == (356, 456)
    assert mask[178, 228] == 255         # centre of the selection
    assert mask[5, 5] == 0               # far outside
    assert r.ok and r.session.count == 1


def test_fill_without_selection_refused():
    pc = FakePC(_state(has_selection=False))
    r = Actions(pc, FakeComfy()).generative_fill("x", n=1)
    assert not r.ok and "place_layer" not in pc.names()


def test_variation_show_replaces_layer():
    pc = FakePC(_state())
    r = Actions(pc, FakeComfy()).generate_image("x", n=3)
    s = r.session
    first = s.layer_id
    s.show(2)
    assert ("delete_layer", 0, first) in pc.calls
    assert s.index == 2 and s.layer_id != first
    # the new layer is placed above the old one before the old one goes
    names = pc.names()
    assert names.index("delete_layer") > len(names) - 3


def test_expand_places_full_canvas_layer():
    pc = FakePC(_state(width=100, height=100))
    plan = ExpandPlan((100, 100), (150, 100), (50, 0))
    r = Actions(pc, FakeComfy()).generative_expand("", n=1, plan=plan, from_crop=False)
    assert r.ok
    sizes = [c for c in pc.calls if c[0] == "run" and c[1] == "image.canvasSize"]
    assert sizes[-1][2]["width"] == 150 and sizes[-1][2]["height"] == 100
    placed = [c for c in pc.calls if c[0] == "place_layer"][0]
    assert placed[3] == (0, 0) and placed[2] == (150, 100)
    mask = np.asarray(placed[5])
    assert mask[50, 10] == 255 and mask[50, 120] == 0


def test_expand_rotated_frame_refused():
    pc = FakePC(_state(crop_angle=5.0))
    plan = ExpandPlan((1000, 800), (1100, 800), (100, 0))
    r = Actions(pc, FakeComfy()).generative_expand("", n=1, plan=plan, from_crop=True)
    assert not r.ok and r.message_fr == ROTATED_MSG
    assert "image.canvasSize" not in pc.names()


def test_expand_layer_mask_ramps_into_old_image():
    pc = FakePC(_state(width=200, height=100))
    plan = ExpandPlan((200, 100), (250, 100), (50, 0))
    Actions(pc, FakeComfy()).generative_expand("", n=1, plan=plan, from_crop=False)
    mask = np.asarray([c for c in pc.calls if c[0] == "place_layer"][0][5]).astype(int)
    row = mask[50]
    assert row[10] == 255                      # added area
    assert 0 < row[50 + 20] < 255              # soft blend 20 px inside the old edge
    assert row[50 + 100] == 0                  # deep inside: original pixels
    assert all(a >= b for a, b in zip(row[40:110], row[41:111]))  # monotonic ramp


def test_expand_reference_is_the_original_image_only():
    """Qwen copies its reference: an empty (grey or stretched) area in it often comes back unchanged.
    The reference is therefore the old image alone; the grown canvas only shapes the latent."""
    pc = CropPC()
    comfy = FakeComfy()
    uploads = {}
    comfy.upload = lambda img, name: uploads.setdefault(name, img) and name
    Actions(pc, comfy).generative_expand("", n=1, from_crop=True)
    ref = next(v for k, v in uploads.items() if "_ref_" in k)
    assert ref.size[0] / ref.size[1] == pytest.approx(1.0, abs=0.02)   # old image is 100x100
    a = np.asarray(ref.resize((100, 100), Image.LANCZOS), dtype=float).ravel()
    b = np.asarray(pc.old, dtype=float).ravel()
    assert np.corrcoef(a, b)[0, 1] > 0.9      # the old image (up to resampling), not the grown canvas


def test_expand_preset_reference_is_exported_before_growing():
    pc = FakePC(_state(width=200, height=100))
    comfy = FakeComfy()
    uploads = {}
    comfy.upload = lambda img, name: uploads.setdefault(name, img) and name
    plan = ExpandPlan((200, 100), (250, 100), (50, 0))
    Actions(pc, comfy).generative_expand("", n=1, plan=plan, from_crop=False)
    ref = next(v for k, v in uploads.items() if "_ref_" in k)
    assert ref.size[0] / ref.size[1] == pytest.approx(2.0, abs=0.05)
    names = pc.names()
    assert names.index("export_composite") < names.index("image.canvasSize")


class CropPC(FakePC):
    """Simulates PhotoCraft committing a crop frame that adds 50 px on the left of a 100x100 image."""

    def __init__(self, added_left=50):
        super().__init__(_state(width=100, height=100, tool="Crop", task_bar_rect=[0, 0, 10, 10]))
        rng = np.random.default_rng(3)
        self.old = Image.fromarray(rng.integers(0, 255, (100, 100, 3), dtype=np.uint8))
        self.new = Image.new("RGB", (100 + added_left, 100), (255, 255, 255))
        self.new.paste(self.old, (added_left, 0))
        self.committed = False
        self.pending = True  # a crop frame is pending: PhotoCraft refuses document commands

    def commit_crop(self):
        self.calls.append(("commit_crop",))
        self.committed = True
        self.pending = False
        self.st.width, self.st.height = self.new.size

    def history_len(self, doc):
        if self.pending:
            raise RuntimeError("PhotoCraft engine.execute: command is unavailable while a modal dialog is open")
        return 2 if self.committed else 1

    def run(self, command, params=None):
        self.calls.append(("run", command, params))
        if command == "edit.undo":
            self.committed = False
        if command == "edit.redo":
            self.committed = True
        return {}

    def export_composite(self, doc, crop=None):
        self.calls.append(("export_composite", doc, crop))
        return (self.new if self.committed else self.old).copy()


def test_expand_from_crop_commits_and_locates_old_image():
    pc = CropPC()
    r = Actions(pc, FakeComfy()).generative_expand("", n=1, from_crop=True)
    assert r.ok, r.message_fr
    assert "commit_crop" in pc.names() and "image.canvasSize" not in pc.names()
    assert pc.committed  # redone after peeking at the old image
    placed = [c for c in pc.calls if c[0] == "place_layer"][0]
    assert placed[2] == (150, 100) and placed[3] == (0, 0)
    mask = np.asarray(placed[5])
    assert mask[50, 10] == 255 and mask[50, 120] == 0


def test_expand_from_crop_that_adds_nothing_is_undone():
    pc = CropPC(added_left=0)
    r = Actions(pc, FakeComfy()).generative_expand("", n=1, from_crop=True)
    assert not r.ok and "au-delà" in r.message_fr
    assert not pc.committed and "place_layer" not in pc.names()


def test_expand_from_rotated_crop_is_undone():
    pc = CropPC()
    pc.new = Image.new("RGB", (150, 100), (255, 255, 255))
    pc.new.paste(pc.old.rotate(180), (50, 0))
    r = Actions(pc, FakeComfy()).generative_expand("", n=1, from_crop=True)
    assert not r.ok and r.message_fr == ROTATED_MSG
    assert not pc.committed and "place_layer" not in pc.names()


def test_expand_model_mask_reaches_48px_inside_with_soft_edge():
    pc = FakePC(_state(width=200, height=100))
    comfy = FakeComfy()
    uploads = {}
    comfy.upload = lambda img, name: uploads.setdefault(name, img) and name
    plan = ExpandPlan((200, 100), (250, 100), (50, 0))
    Actions(pc, comfy).generative_expand("", n=1, plan=plan, from_crop=False)
    m = next(v for k, v in uploads.items() if "_mask_" in k)
    a = np.asarray(m.resize((250, 100))).astype(int)
    row = a[50]
    assert row[50 + 30] >= 200            # regenerated well inside the old edge
    assert 0 < row[50 + 52] < 255         # soft transition, no hard border for the sampler
    assert row[50 + 120] == 0


# ---- review fixes -------------------------------------------------------------
from assistant.comfy import ComfyError


class HistPC(FakePC):
    """FakePC with an undo history, layer-id document lookup and a configurable target document."""

    def __init__(self, st, doc_for_ids=0, **kw):
        super().__init__(st, **kw)
        self.hist = ["Open"]
        self.doc_for_ids = doc_for_ids

    def history_len(self, doc):
        return len(self.hist)

    def run(self, command, params=None):
        self.calls.append(("run", command, params))
        if command == "edit.undo":
            self.hist.pop()
        elif command in ("image.canvasSize", "layer.new.layerFromBackground"):
            self.hist.append(command)
        return {}

    def find_document_by_ids(self, ids):
        self.calls.append(("find_by_ids", tuple(ids)))
        return self.doc_for_ids


class ScriptedComfy(FakeComfy):
    """Fails on the Nth generation (1-based) with `exc`, reports progress, records order."""

    def __init__(self, fail_at=None, exc=None, log=None):
        super().__init__()
        self.fail_at, self.exc, self.n = fail_at, exc, 0
        self.log = log if log is not None else []

    def run(self, prompt, on_progress=None):
        self.n += 1
        self.log.append(("gen", self.n))
        if on_progress:
            on_progress(0.5)
        if self.fail_at == self.n:
            raise self.exc
        return super().run(prompt, on_progress)


def test_first_variant_is_placed_before_the_others_are_generated():
    log = []
    pc = HistPC(_state())
    pc.place_layer = (lambda orig: (lambda *a, **k: (log.append(("place",)), orig(*a, **k))[1]))(pc.place_layer)
    Actions(pc, ScriptedComfy(log=log)).generate_image("x", n=3)
    assert log[:3] == [("gen", 1), ("place",), ("gen", 2)]


def test_cancel_after_first_variant_keeps_what_was_made():
    pc = HistPC(_state())
    r = Actions(pc, ScriptedComfy(fail_at=2, exc=ComfyError("Annulé"))).generate_image("x", n=3)
    assert r.ok and r.session.count == 1 and r.session.layer_id is not None


def test_progress_label_shows_variant_counter():
    labels = []
    pc = HistPC(_state())
    Actions(pc, ScriptedComfy()).generate_image("x", n=2, progress=lambda f, lab: labels.append(lab))
    assert any("1/2" in l for l in labels) and any("2/2" in l for l in labels)


def test_expand_failure_rolls_the_canvas_back():
    pc = HistPC(_state(width=100, height=100))
    plan = ExpandPlan((100, 100), (150, 100), (50, 0))
    with pytest.raises(ComfyError):
        Actions(pc, ScriptedComfy(fail_at=1, exc=ComfyError("boom"))).generative_expand("", n=1, plan=plan)
    assert pc.hist == ["Open"]
    assert "place_layer" not in pc.names()


def test_expand_from_crop_where_old_image_is_lost_is_undone():
    pc = CropPC()
    pc.new = Image.new("RGB", (150, 100), (255, 255, 255))   # nothing of the old image left
    r = Actions(pc, FakeComfy()).generative_expand("", n=1, from_crop=True)
    assert not r.ok and not pc.committed and "place_layer" not in pc.names()


def test_result_lands_in_the_document_found_by_layer_ids():
    sel = Image.new("L", (1000, 800), 0)
    sel.paste(255, (400, 300, 600, 400))
    pc = HistPC(_state(index=0, has_selection=True, selection_bounds=(400, 300, 600, 400), layer_ids=[7, 8]),
                doc_for_ids=2, sel_mask=sel)
    Actions(pc, FakeComfy()).generative_fill("x", n=1)
    placed = [c for c in pc.calls if c[0] == "place_layer"][0]
    assert placed[1] == 2
    assert ("find_by_ids", (7, 8)) in pc.calls


def test_new_prompt_in_result_mode_is_used():
    pc = HistPC(_state(width=100, height=100))
    comfy = FakeComfy()
    a = Actions(pc, comfy)
    r = a.generative_expand("", n=1, plan=ExpandPlan((100, 100), (150, 100), (50, 0)))
    a.more(r.session, 1, text="un phare")
    last = comfy.prompts[-1]
    enc = next(n for n in last.values() if n["class_type"] == "TextEncodeQwenImage21")
    assert "un phare" in enc["inputs"]["prompt"]
    assert r.session.count == 2


# ---- generate background behind a cut-out subject ------------------------------------
class SubjectPC(HistPC):
    """Active layer 7 = a cut-out subject: an opaque disc on transparency, above layer 3."""

    def __init__(self, opaque=False):
        super().__init__(_state(width=200, height=100, active_layer=7, layer_ids=[7, 3]))
        img = Image.new("RGBA", (200, 100), (0, 0, 0, 0 if not opaque else 255))
        from PIL import ImageDraw
        ImageDraw.Draw(img).ellipse((80, 20, 140, 90), fill=(200, 120, 40, 255))
        self.layer_img = img

    def export_layer_rgba(self, doc, layer_id):
        self.calls.append(("export_layer_rgba", doc, layer_id))
        return self.layer_img.copy()


def _uploads(comfy):
    ups = {}
    comfy.upload = lambda img, name: ups.setdefault(name, img) and name
    return ups


def test_generate_background_refuses_a_layer_without_transparency():
    pc = SubjectPC(opaque=True)
    r = Actions(pc, FakeComfy()).generate_background("une plage", n=1)
    assert not r.ok and r.message_fr == "Sélectionnez le calque détouré"
    assert "place_layer" not in pc.names()


def test_generate_background_needs_a_prompt():
    pc = SubjectPC()
    r = Actions(pc, FakeComfy()).generate_background("  ", n=1)
    assert not r.ok and "arrière-plan" in r.message_fr


def test_generate_background_masks_everything_but_the_subject_core():
    pc = SubjectPC()
    comfy = FakeComfy()
    ups = _uploads(comfy)
    Actions(pc, comfy).generate_background("une plage", n=1)
    m = np.asarray(next(v for k, v in ups.items() if "_mask_" in k).resize((200, 100)))
    assert m[5, 5] >= 200          # background: generated
    assert m[55, 110] <= 50        # centre of the subject: kept
    ref = next(v for k, v in ups.items() if "_ref_" in k).resize((200, 100)).convert("RGB")
    assert ref.getpixel((5, 5)) == (128, 128, 128)       # background shown as the empty grey area
    r, g, b = ref.getpixel((110, 55))
    assert r > 150 and g < 160                            # the subject itself is visible


def test_generate_background_layer_goes_right_behind_the_subject():
    pc = SubjectPC()
    r = Actions(pc, FakeComfy()).generate_background("une plage", n=2)
    placed = [c for c in pc.calls if c[0] == "place_layer"][0]
    assert placed[2] == (200, 100) and placed[3] == (0, 0)
    assert placed[4] == "Arrière-plan : une plage"
    assert placed[5] is None                               # full layer, no mask: it sits behind
    assert placed[6] == 7                                  # placed above the subject…
    new_id = r.session.layer_id
    assert ("run", "layer.arrange.sendBackward", {"layer": new_id}) in pc.calls   # …then sent just below it
    # switching variant keeps it behind: the new one is placed above the old one, which is below the subject
    r.session.show(1)
    last = [c for c in pc.calls if c[0] == "place_layer"][-1]
    assert last[6] == new_id


# ---- harmonise subject / background colours -----------------------------------------------
class HarmoPC(SubjectPC):
    """Subject (layer 7, cold blue disc) over background (layer 3, warm orange)."""

    def __init__(self, below=3):
        super().__init__()
        from PIL import ImageDraw
        self.layer_img = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
        ImageDraw.Draw(self.layer_img).ellipse((60, 10, 140, 90), fill=(70, 90, 160, 255))
        self.bg_img = Image.new("RGBA", (200, 100), (215, 150, 80, 255))
        self.below = below

    def layer_below(self, doc, layer_id):
        return self.below if layer_id == 7 else None

    def export_layer_rgba(self, doc, layer_id):
        self.calls.append(("export_layer_rgba", doc, layer_id))
        return (self.layer_img if layer_id == 7 else self.bg_img).copy()

    def export_composite(self, doc, crop=None):
        self.calls.append(("export_composite", doc, crop))
        comp = self.bg_img.copy()
        comp.alpha_composite(self.layer_img)
        return comp.convert("RGB")


OPTS = dict(density=True, definition=True, wb=True, saturation=True)


def _placed(pc):
    return [c for c in pc.calls if c[0] == "place_layer"]


def test_harmonise_subject_to_background_warms_the_subject_above_it():
    pc = HarmoPC()
    r = Actions(pc, FakeComfy()).harmonize("subject", strength=1.0, output="pixels", **OPTS)
    assert r.ok, r.message_fr
    p = _placed(pc)[0]
    assert p[4] == "Sujet harmonisé" and p[6] == 7            # right above the subject
    assert np.asarray(p[5])[50, 100] >= 250 and np.asarray(p[5])[5, 5] == 0   # mask = subject alpha
    img = r.session.images[0]
    r_, g_, b_ = img.getpixel((100, 50))
    assert r_ > b_                                             # the cold subject now has the warm cast


def test_harmonise_background_to_subject_adds_a_layer_above_the_background():
    pc = HarmoPC()
    r = Actions(pc, FakeComfy()).harmonize("background", strength=1.0, output="pixels", **OPTS)
    assert r.ok
    p = _placed(pc)[0]
    assert p[4] == "Fond harmonisé" and p[6] == 3               # above the background, under the subject
    r_, g_, b_ = r.session.images[0].getpixel((5, 5))
    assert b_ > 80                                             # the warm background moved towards the blue subject


def test_harmonise_needs_a_layer_below_a_cutout_and_an_option():
    assert Actions(HarmoPC(below=None), FakeComfy()).harmonize("subject", **OPTS).message_fr == \
        "Il faut un calque de fond sous le sujet"
    pc = HarmoPC()
    pc.layer_img = Image.new("RGBA", (200, 100), (10, 10, 10, 255))
    assert Actions(pc, FakeComfy()).harmonize("subject", **OPTS).message_fr == "Sélectionnez le calque détouré"
    r = Actions(HarmoPC(), FakeComfy()).harmonize("subject", density=False, definition=False, wb=False,
                                                    saturation=False)
    assert not r.ok and "Cochez" in r.message_fr


def test_harmonise_with_ai_runs_a_light_partial_denoise_on_the_subject():
    pc = HarmoPC()
    comfy = FakeComfy()
    ups = _uploads(comfy)
    r = Actions(pc, comfy).harmonize("subject", strength=0.5, use_ai=True, n=2, **OPTS)
    assert r.ok and r.session.count == 2
    wf = comfy.prompts[-1]
    sig = next(n for n in wf.values() if n["class_type"] == "ManualSigmas")["inputs"]["sigmas"]
    assert not sig.startswith("1.0")                           # starts part-way: the subject is kept
    enc = next(n for n in wf.values() if n["class_type"] == "TextEncodeQwenImage21")["inputs"]["prompt"]
    assert "white balance" in enc and "background" in enc
    m = np.asarray(next(v for k, v in ups.items() if "_mask_" in k).resize((200, 100)))
    assert m[50, 100] >= 200 and m[5, 5] <= 50                 # only the subject is reworked
    p = _placed(pc)[0]
    assert p[6] == 7 and p[4] == "Sujet harmonisé (IA)"


def test_harmonise_as_adjustment_layers_targets_the_right_layer_and_regions(monkeypatch):
    import assistant.adjust as adj
    seen = {}

    def fake(pc, doc, target_layer, target_mask, ref_mask, **opts):
        seen.update(target_layer=target_layer, tm=target_mask, rm=ref_mask, opts=opts)
        return [101, 102, 103]

    monkeypatch.setattr(adj, "harmonize_with_layers", fake)
    pc = HarmoPC()
    r = Actions(pc, FakeComfy()).harmonize("subject", strength=0.6, output="layers", **OPTS)
    assert r.ok and "3 calques de réglage" in r.message_fr
    assert seen["target_layer"] == 7
    assert seen["tm"][50, 100] and not seen["tm"][5, 5]          # subject core
    assert seen["rm"][5, 5] and not seen["rm"][50, 100]          # background outside the subject
    assert seen["opts"]["strength"] == 0.6
    assert "place_layer" not in pc.names()                       # nothing baked

    r = Actions(HarmoPC(), FakeComfy()).harmonize("background", output="layers", **OPTS)
    assert seen["target_layer"] == 3 and seen["tm"][5, 5] and seen["rm"][50, 100]


def test_generated_layer_is_selected_so_its_variants_show():
    pc = FakePC(_state())
    r = Actions(pc, FakeComfy()).generate_image("x", n=2)
    assert ("run", "layer.select", {"layer": r.session.layer_id}) in pc.calls
    r.session.show(1)
    assert pc.calls[-1] == ("run", "layer.select", {"layer": r.session.layer_id})


def _workflow_kinds(comfy):
    return [{n["class_type"] for n in p.values()} for p in comfy.prompts]


def test_subject_isolation_uses_the_hr_matting_model_by_default():
    pc = LayerPC(_state(active_layer=7))
    comfy = SpeckComfy()
    Actions(pc, comfy).remove_background()
    kinds = _workflow_kinds(comfy)[0]
    assert "BarreIA_RemoveBackgroundHR" in kinds and "BarreIA_ViTMatteRefine" not in kinds


def test_hair_refine_option_adds_vitmatte():
    pc = LayerPC(_state(active_layer=7))
    comfy = SpeckComfy()
    a = Actions(pc, comfy)
    a.hair_refine = True
    a.select_subject()
    assert "BarreIA_ViTMatteRefine" in _workflow_kinds(comfy)[0]


# ---- remove object ---------------------------------------------------------------------------
class RemoveComfy(FakeComfy):
    """SAM answers with `sam` (L image, crop-sized) or a full plane; LaMa answers a flat colour."""

    def __init__(self, sam=None):
        super().__init__()
        self.sam = sam

    def run(self, prompt, on_progress=None):
        self.prompts.append(prompt)
        kinds = {n["class_type"] for n in prompt.values()}
        load = next(n for n in prompt.values() if n["class_type"] == "LoadImage")
        size = self.uploaded[load["inputs"]["image"]].size
        if "SAM3_Detect" in kinds:
            return [(self.sam.resize(size) if self.sam is not None else Image.new("L", size, 255)).convert("RGB")]
        if "BarreIA_LamaInpaint" in kinds:   # a flat surface stays the same flat surface
            return [self.uploaded[load["inputs"]["image"]].convert("RGB").copy()]
        return super().run(prompt, on_progress)

    uploaded = {}

    def upload(self, img, name):
        self.uploaded[name] = img
        return name


def _remove_pc():
    sel = Image.new("L", (1000, 800), 0)
    ImageDraw.Draw(sel).rectangle((300, 250, 700, 550), fill=255)          # rough rectangle
    return HistPC(_state(has_selection=True, selection_bounds=(300, 250, 701, 551), layer_ids=[1]), sel_mask=sel)


def test_remove_object_erases_only_the_object_found_in_a_rough_selection():
    pc = _remove_pc()
    x, y, w, h = context_rect((300, 250, 701, 551), (1000, 800))
    sam = Image.new("L", (w, h), 0)
    ImageDraw.Draw(sam).ellipse((450 - x, 350 - y, 550 - x, 450 - y), fill=255)   # the object in the middle
    r = Actions(pc, RemoveComfy(sam)).remove_object(n=1)
    assert r.ok and "objet" in r.message_fr
    p = [c for c in pc.calls if c[0] == "place_layer"][0]
    assert p[4] == "Objet supprimé" and p[3] == (x, y) and p[2] == (w, h)
    m = np.asarray(p[5])
    assert m[400 - y, 500 - x] >= 250                        # the object is replaced
    assert m[260 - y, 310 - x] == 0                          # the rest of the rough selection is kept


def test_remove_object_falls_back_to_the_selection_when_sam_grabs_the_surface():
    pc = _remove_pc()
    r = Actions(pc, RemoveComfy(None)).remove_object(n=1)
    assert r.ok and "sélection" in r.message_fr
    x, y, w, h = context_rect((300, 250, 701, 551), (1000, 800))
    m = np.asarray([c for c in pc.calls if c[0] == "place_layer"][0][5])
    assert m[260 - y, 310 - x] >= 250


def test_remove_object_needs_a_selection():
    r = Actions(HistPC(_state(has_selection=False)), RemoveComfy()).remove_object()
    assert not r.ok and "sélection" in r.message_fr


def test_more_versions_of_a_removal_come_from_qwen():
    pc = _remove_pc()
    comfy = RemoveComfy(None)
    a = Actions(pc, comfy)
    r = a.remove_object(n=1)
    a.more(r.session, 2)
    assert r.session.count == 3
    assert any("TextEncodeQwenImage21" in {n["class_type"] for n in p.values()} for p in comfy.prompts)


def test_remove_object_takes_the_cast_shadow_and_refines_from_lama_for_more_versions():
    pc = _remove_pc()
    x, y, w, h = context_rect((300, 250, 701, 551), (1000, 800))
    sam = Image.new("L", (w, h), 0)
    ImageDraw.Draw(sam).ellipse((450 - x, 350 - y, 550 - x, 450 - y), fill=255)
    comfy = RemoveComfy(sam)
    a = Actions(pc, comfy)
    r = a.remove_object(n=1)
    lama_runs = [p for p in comfy.prompts if "BarreIA_LamaInpaint" in {n["class_type"] for n in p.values()}]
    assert len(lama_runs) == 2                     # a first fill to see the shadow, then the real one
    a.more(r.session, 1)
    last = comfy.prompts[-1]
    sig = next(n for n in last.values() if n["class_type"] == "ManualSigmas")["inputs"]["sigmas"]
    assert not sig.startswith("1.0")               # Qwen reworks the LaMa result, it does not start from scratch


def test_remove_object_reports_numbered_steps():
    pc = _remove_pc()
    x, y, w, h = context_rect((300, 250, 701, 551), (1000, 800))
    sam = Image.new("L", (w, h), 0)
    ImageDraw.Draw(sam).ellipse((450 - x, 350 - y, 550 - x, 450 - y), fill=255)
    labels = []
    Actions(pc, RemoveComfy(sam)).remove_object(n=1, progress=lambda f, lab: labels.append((f, lab)))
    steps = [lab.split(" · ")[0] for f, lab in labels if lab.startswith("Étape")]
    assert steps[0] == "Étape 1/5" and steps[-1] == "Étape 5/5"
    order = [int(s.split()[1].split("/")[0]) for s in steps]
    assert order == sorted(order)                                    # never goes backwards
    fr = [f for f, lab in labels if lab.startswith("Étape")]
    assert fr == sorted(fr) and fr[0] == 0.0                         # the bar fills step by step


class PlateComfy(FakeComfy):
    """Qwen keeps the subject in its core (as the real fill does: the core is not regenerated); the
    background-only pass paints its mask in plain green."""

    def __init__(self):
        super().__init__()
        self.ups = {}
        self.upload = lambda img, name: self.ups.setdefault(name, img) and name

    def run(self, prompt, on_progress=None):
        self.prompts.append(prompt)
        kinds = {n["class_type"] for n in prompt.values()}
        loads = [n["inputs"]["image"] for n in prompt.values() if n["class_type"] == "LoadImage"]
        if "BarreIA_LamaInpaint" in kinds:
            img = self.ups[loads[0]].convert("RGB").copy()
            mask = next(self.ups[n["inputs"]["image"]] for n in prompt.values()
                        if n["class_type"] in ("LoadImageMask",) or (n["class_type"] == "LoadImage" and n["inputs"]["image"] != loads[0]))
            img.paste((20, 200, 20), mask=mask.convert("L"))
            return [img]
        src = next(self.ups[x] for x in loads if "_img_" in x).convert("RGB").copy()
        text = " ".join(str(v) for n in prompt.values() for v in n["inputs"].values() if isinstance(v, str))
        if "no people" in text:                                    # the plate pass fills its mask
            mask = next(self.ups[x] for x in loads + [n["inputs"]["image"] for n in prompt.values()
                        if n["class_type"] == "LoadImageMask"] if "_mask_" in x)
            src.paste((20, 200, 20), mask=mask.convert("L").resize(src.size))
        return [src]                                               # the subject stays in the core


def test_generated_background_layer_holds_only_the_background():
    """The kept layer is a clean plate: where the subject was, background continues (the subject's
    own layer stays above it)."""
    pc = SubjectPC()
    placed_imgs = []
    orig = pc.place_layer

    def place(doc, image, xy, name, mask=None, above_layer=None):
        placed_imgs.append(image)
        return orig(doc, image, xy, name, mask, above_layer)
    pc.place_layer = place
    r = Actions(pc, PlateComfy()).generate_background("une plage", n=1)
    r.session.finalize()                                           # the user keeps it
    plate = placed_imgs[-1].convert("RGB")
    r, g, b = plate.getpixel((110, 55))                            # centre of the subject
    assert (r, g, b) != (200, 120, 40) and g > r                   # background continues, not the subject
    assert plate.getpixel((5, 5)) != (200, 120, 40)


def _qwen_runs(comfy):
    return sum(1 for p in comfy.prompts if any(n["class_type"] == "SamplerCustomAdvanced" for n in p.values()))


def _capture_places(pc):
    placed = []
    orig = pc.place_layer

    def place(doc, image, xy, name, mask=None, above_layer=None):
        placed.append(image)
        return orig(doc, image, xy, name, mask, above_layer)
    pc.place_layer = place
    return placed


def test_background_variants_are_made_in_one_pass_each():
    """Browsing variants needs no clean plate (the subject covers that area): one Qwen run per variant."""
    pc = SubjectPC()
    comfy = PlateComfy()
    r = Actions(pc, comfy).generate_background("une plage", n=3)
    assert _qwen_runs(comfy) == 3
    assert r.session.needs_finish


def test_finishing_cleans_only_the_kept_variant_once():
    pc = SubjectPC()
    comfy = PlateComfy()
    placed = _capture_places(pc)
    r = Actions(pc, comfy).generate_background("une plage", n=3)
    s = r.session
    s.show(2)
    old = s.layer_id
    s.finalize(keep_selected=3)                                  # the user went on to layer 3
    assert _qwen_runs(comfy) == 4                                 # one plate pass, for variant 3 only
    assert placed[-1].convert("RGB").getpixel((110, 55)) != (200, 120, 40)   # subject gone from the plate
    assert s.layer_id != old and ("delete_layer", s.doc, old) in pc.calls
    assert pc.calls[-1] == ("run", "layer.select", {"layer": 3})  # the user's selection is given back
    assert not s.needs_finish
    s.finalize(keep_selected=3)
    assert _qwen_runs(comfy) == 4                                 # nothing more to do


def test_other_generations_need_no_finishing():
    pc = FakePC(_state())
    r = Actions(pc, FakeComfy()).generate_image("a lighthouse", n=1)
    assert not r.session.needs_finish
