import numpy as np
import pytest
from PIL import Image

from assistant.actions import Actions, ROTATED_MSG
from assistant.geometry import ExpandPlan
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

    def names(self):
        return [c[0] if c[0] != "run" else c[1] for c in self.calls]


class FakeComfy:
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
        if "RemoveBackground" in kinds or "SAM3_Detect" in kinds:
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


def test_remove_background_masks_active_layer():
    pc = FakePC(_state(active_layer=7))
    r = Actions(pc, FakeComfy()).remove_background()
    assert r.ok
    assert ("reveal", 0, 7) in pc.calls
    assert ("run", "select.deselect", {}) in pc.calls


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


def test_expand_reference_has_no_hard_edge():
    """The model copies hard edges from its reference: the added area must continue the border pixels."""
    pc = FakePC(_state(width=200, height=100))
    comfy = FakeComfy()
    uploads = {}
    comfy.upload = lambda img, name: uploads.setdefault(name, img) and name
    plan = ExpandPlan((200, 100), (250, 100), (50, 0))
    Actions(pc, comfy).generative_expand("", n=1, plan=plan, from_crop=False)
    ref = next(v for k, v in uploads.items() if "_ref_" in k)
    a = np.asarray(ref.convert("RGB")).astype(int)
    scale = a.shape[1] / 250
    edge = int(50 * scale)
    # FakePC's composite is a flat (10,20,30): no grey 128 may appear next to it
    assert abs(a[a.shape[0] // 2, edge - 3] - np.array([10, 20, 30])).max() < 20
