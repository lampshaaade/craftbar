import shutil
from pathlib import Path

import pytest

from assistant.actions import Actions
from assistant.comfy import ComfyClient
from assistant.geometry import expand_preset
from assistant.pc import BRIDGE_DIR, PhotoCraft

pytestmark = pytest.mark.live
FIX = Path(__file__).parent / "fixtures" / "cat.png"
CHECKS = Path(r"H:\AI\outputs\checks")


def _open(pc, name):
    shutil.copy(FIX, Path(BRIDGE_DIR) / name)
    pc.call("app.open", {"path": name})
    return pc.call("ui.inspect")["session"]["active"]


@pytest.fixture
def env():
    CHECKS.mkdir(parents=True, exist_ok=True)
    pc, comfy = PhotoCraft(), ComfyClient()
    comfy.ensure_running()
    idx = _open(pc, "live_act.png")
    yield pc, Actions(pc, comfy), idx
    # Close ONLY the documents these tests opened (named live_*): never the user's own work.
    docs = pc.call("ui.inspect")["session"]["documents"]
    for d in sorted(docs, key=lambda d: -d["index"]):
        if str(d.get("name", "")).startswith("live_"):
            pc.run("file.close", {"document": d["index"], "save": False})
    for f in Path(BRIDGE_DIR).glob("live_*.png"):
        f.unlink()


def _snap(pc, idx, name):
    pc.export_composite(idx).save(CHECKS / name)


def test_live_select_subject(env):
    pc, a, idx = env
    r = a.select_subject()
    assert r.ok
    st = pc.state()
    assert st.has_selection
    x0, y0, x1, y1 = st.selection_bounds
    assert 200 < x0 < 400 and x1 > 700 and y0 < 250  # the cat


def test_live_remove_background(env):
    pc, a, idx = env
    assert a.remove_background().ok
    layers = pc.run("document.inspect", {"document": idx})["layers"]
    assert any(l["hasMask"] for l in layers)
    assert not pc.state().has_selection
    _snap(pc, idx, "remove_background.png")


def test_live_fill_removes_bowl(env):
    pc, a, idx = env
    pc.run("select.rect", {"x": 40, "y": 720, "width": 320, "height": 180})
    r = a.generative_fill("", n=2)
    assert r.ok and r.session.count == 2
    _snap(pc, idx, "fill_v1.png")
    r.session.show(1)
    _snap(pc, idx, "fill_v2.png")
    names = [l["name"] for l in pc.run("document.inspect", {"document": idx})["layers"]]
    assert names.count("Remplissage génératif") == 1


def test_fill_lands_in_origin_document(env):
    pc, a, idx = env
    pc.run("select.rect", {"x": 40, "y": 720, "width": 320, "height": 180})
    import threading
    other = {}

    def open_other():
        import time
        time.sleep(3)
        other["idx"] = _open(PhotoCraft(), "live_other.png")

    t = threading.Thread(target=open_other)
    t.start()
    r = a.generative_fill("a red apple", n=1)
    t.join()
    assert r.ok
    assert pc.find_document(r.session.layer_id) == idx


def test_live_expand_16_9(env):
    pc, a, idx = env
    plan = expand_preset((1024, 1024), "16:9")
    r = a.generative_expand("", n=1, plan=plan)
    assert r.ok
    st = pc.state()
    assert (st.width, st.height) == plan.new_size
    _snap(pc, idx, "expand_16_9.png")


def test_live_expand_from_crop_frame(env):
    pc, a, idx = env
    import time
    # show the frame, then drag its left handle outward (a drag that starts outside would turn it)
    pc.call("ui.pointer", {"tool": "crop", "events": [{"kind": "down", "x": 512, "y": 512},
                                                      {"kind": "up", "x": 512, "y": 512}]})
    time.sleep(0.5)
    pc.call("ui.pointer", {"tool": "crop", "events": [{"kind": "down", "x": 1, "y": 512},
                                                      {"kind": "move", "x": -150, "y": 512},
                                                      {"kind": "up", "x": -300, "y": 512}]})
    time.sleep(1)
    if not pc.call("ui.inspect")["taskBar"].get("visible"):
        pytest.skip("PhotoCraft's window is not drawing (minimised or hidden): simulated crop drags never apply")
    r = a.generative_expand("", n=1, from_crop=True)
    assert r.ok, r.message_fr
    # the frame now runs past the image's left edge: that strip must now hold generated pixels
    import numpy as np
    img = np.asarray(pc.export_composite(idx).convert("L"), dtype=np.float32)
    strip = img[:, :40]
    assert strip.std() > 3 and strip.mean() < 250   # not the flat white of an empty extension
    _snap(pc, idx, "expand_from_crop.png")


def test_live_generate_background_behind_cutout(env):
    pc, a, idx = env
    assert a.remove_background().ok                       # the cat becomes a cut-out layer
    subject = pc.state().active_layer
    r = a.generate_background("a sunny beach with the sea behind", n=1)
    assert r.ok, r.message_fr
    layers = pc.run("document.inspect", {"document": idx})["layers"]   # top first
    ids = [l["id"] for l in layers]
    assert ids.index(r.session.layer_id) == ids.index(subject) + 1     # right below the subject
    _snap(pc, idx, "background_beach.png")


def test_live_kept_background_is_finished_into_a_clean_plate(env):
    """Variants are made in one pass; leaving them makes the kept one a clean plate, in place."""
    import numpy as np
    pc, a, idx = env
    assert a.remove_background().ok
    subject = pc.state().active_layer
    cat = np.asarray(pc.export_layer_rgba(idx, subject))
    r = a.generate_background("a sunny beach with the sea behind", n=1)
    assert r.ok and r.session.needs_finish
    before = np.asarray(pc.export_layer_rgba(idx, r.session.layer_id).convert("RGB")).astype(int)
    r.session.finalize(keep_selected=subject)
    s = r.session
    assert not s.needs_finish
    ids = [l["id"] for l in pc.run("document.inspect", {"document": idx})["layers"]]
    assert ids.index(s.layer_id) == ids.index(subject) + 1             # still right below the subject
    assert pc.state().active_layer == subject                          # the user's selection is kept
    after = np.asarray(pc.export_layer_rgba(idx, s.layer_id).convert("RGB")).astype(int)
    core = cat[..., 3] >= 250
    # where the cat was, the plate no longer shows it
    assert np.abs(after[core] - cat[..., :3][core]).mean() > 3 * max(1.0, np.abs(before[core] - cat[..., :3][core]).mean() / 10)
    pc.export_layer_rgba(idx, s.layer_id).save(CHECKS / "background_plate.png")


def _cutout_on_generated_background(pc, a):
    assert a.remove_background().ok
    subject = pc.state().active_layer
    assert a.generate_background("a snowy mountain at dusk, cold blue light", n=1).ok
    pc.run("layer.select", {"layer": subject})
    return subject


def test_live_harmonize_subject_to_background(env):
    pc, a, idx = env
    subject = _cutout_on_generated_background(pc, a)
    _snap(pc, idx, "harmo_before.png")
    r = a.harmonize("subject", strength=0.8, output="pixels")
    assert r.ok, r.message_fr
    ids = [l["id"] for l in pc.run("document.inspect", {"document": idx})["layers"]]
    assert ids.index(r.session.layer_id) == ids.index(subject) - 1      # right above the subject
    _snap(pc, idx, "harmo_subject_to_bg.png")


def test_live_harmonize_background_to_subject_and_ai(env):
    pc, a, idx = env
    subject = _cutout_on_generated_background(pc, a)
    r = a.harmonize("background", strength=0.8, output="pixels")
    assert r.ok, r.message_fr
    _snap(pc, idx, "harmo_bg_to_subject.png")
    pc.delete_layer(idx, r.session.layer_id)
    pc.run("layer.select", {"layer": subject})
    r = a.harmonize("subject", strength=0.6, use_ai=True, n=1)
    assert r.ok, r.message_fr
    _snap(pc, idx, "harmo_subject_ai.png")


def test_live_harmonize_as_adjustment_layers(env):
    import numpy as np
    from assistant.adjust import CB_NAME, CURVES_NAME, SAT_NAME, lum
    pc, a, idx = env
    subject = _cutout_on_generated_background(pc, a)
    subj = np.asarray(pc.export_layer_rgba(idx, subject).getchannel("A")) >= 200
    before = np.asarray(pc.export_composite(idx), dtype=float)
    r = a.harmonize("subject", strength=0.7)
    assert r.ok, r.message_fr
    layers = pc.run("document.inspect", {"document": idx})["layers"]
    adj = [l for l in layers if l["kind"] == "Adjustment"]
    assert [l["name"] for l in adj] == [SAT_NAME, CB_NAME, CURVES_NAME]        # top first
    assert all(l["clipped"] for l in adj)
    ids = [l["id"] for l in layers]
    assert ids.index(adj[-1]["id"]) == ids.index(subject) - 1                   # stacked right on the subject
    after = np.asarray(pc.export_composite(idx), dtype=float)
    assert np.allclose(lum(after)[~subj & (lum(before) > -1)][:5000], lum(before)[~subj][:5000], atol=1)  # background untouched
    assert abs(lum(after)[subj].mean() - lum(before)[subj].mean()) > 1         # the subject did change
    _snap(pc, idx, "harmo_layers.png")
    for l in adj:
        print(l["name"], l["adjustment"]["params"] if l["adjustment"]["kind"] != "hueSaturation"
              else l["adjustment"]["params"]["saturation"])
