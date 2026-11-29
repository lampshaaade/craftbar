import shutil
from pathlib import Path

import pytest
from PIL import Image

from assistant.pc import BRIDGE_DIR, PhotoCraft

pytestmark = pytest.mark.live
FIX = Path(__file__).parent / "fixtures" / "cat.png"


@pytest.fixture
def pc_doc():
    shutil.copy(FIX, Path(BRIDGE_DIR) / "live_cat.png")
    pc = PhotoCraft()
    pc.call("app.open", {"path": "live_cat.png"})
    idx = pc.call("ui.inspect")["session"]["active"]
    yield pc, idx
    pc.run("document.activate", {"document": idx})
    pc.run("file.close", {"document": idx, "save": False})
    (Path(BRIDGE_DIR) / "live_cat.png").unlink(missing_ok=True)


def test_live_state(pc_doc):
    pc, idx = pc_doc
    st = pc.state()
    assert st.index == idx and (st.width, st.height) == (1024, 1024)
    assert st.has_selection is False


def test_live_export_roundtrip(pc_doc):
    pc, idx = pc_doc
    im = pc.export_composite(idx)
    assert im.size == (1024, 1024) and im.mode == "RGB"
    crop = pc.export_composite(idx, crop=(100, 200, 300, 150))
    assert crop.size == (300, 150)


def test_live_mask_to_selection(pc_doc):
    pc, idx = pc_doc
    m = Image.new("L", (1024, 1024), 0)
    m.paste(255, (100, 200, 200, 300))
    pc.mask_to_selection(idx, m)
    st = pc.state()
    assert st.has_selection
    x0, y0, x1, y1 = st.selection_bounds
    assert abs(x0 - 100) <= 1 and abs(y0 - 200) <= 1 and abs(x1 - 200) <= 1 and abs(y1 - 300) <= 1
    sel = pc.export_selection_mask(idx)
    assert sel.getpixel((150, 250)) > 200 and sel.getpixel((50, 50)) < 50
    assert len(pc.state().layer_ids) == 1  # temp layer removed


def test_live_place_layer_with_mask(pc_doc):
    pc, idx = pc_doc
    m = Image.new("L", (200, 100), 255)
    lid = pc.place_layer(idx, Image.new("RGB", (200, 100), (255, 0, 0)), (50, 60), "Test IA", m)
    layers = pc.run("document.inspect", {"document": idx})["layers"]
    layer = next(l for l in layers if l["id"] == lid)
    assert layer["name"] == "Test IA" and layer["hasMask"]
    assert layer["bounds"][:2] == [50, 60]
    assert pc.find_document(lid) == idx


def test_live_reveal_selection_as_mask_on_background(pc_doc):
    pc, idx = pc_doc
    pc.run("select.rect", {"x": 10, "y": 10, "width": 100, "height": 100})
    lid = pc.state().active_layer
    pc.reveal_selection_as_mask(idx, lid)
    layer = next(l for l in pc.run("document.inspect", {"document": idx})["layers"] if l["id"] == pc.state().active_layer)
    assert layer["hasMask"]


def test_live_export_layer_rgba_keeps_the_mask_as_alpha(pc_doc):
    pc, idx = pc_doc
    lid = pc.state().active_layer
    pc.run("select.rect", {"x": 100, "y": 100, "width": 200, "height": 200})
    pc.reveal_selection_as_mask(idx, lid)
    pc.run("select.deselect", {}) if pc.state().has_selection else None
    lid = pc.state().active_layer
    im = pc.export_layer_rgba(idx, lid)
    assert im.mode == "RGBA" and im.size == (1024, 1024)
    assert im.getpixel((200, 200))[3] >= 250 and im.getpixel((10, 10))[3] == 0   # masks round to 254


def test_live_add_and_set_clipped_adjustment(pc_doc):
    pc, idx = pc_doc
    base = pc.state().active_layer
    lid = pc.add_adjustment(idx, "colorBalance", {"midtones": [30, 0, -30], "shadows": [0, 0, 0],
                                                   "highlights": [0, 0, 0], "preserveLuminosity": True},
                            base, "Test CB")
    layer = next(l for l in pc.run("document.inspect", {"document": idx})["layers"] if l["id"] == lid)
    assert layer["kind"] == "Adjustment" and layer["name"] == "Test CB"
    before = pc.export_composite(idx).getpixel((512, 512))
    pc.set_adjustment(lid, {"midtones": [-60, 0, 60]})
    layer = next(l for l in pc.run("document.inspect", {"document": idx})["layers"] if l["id"] == lid)
    assert layer["adjustment"]["params"]["midtones"][0] == -60
    after = pc.export_composite(idx).getpixel((512, 512))
    assert after != before
