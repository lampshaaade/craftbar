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
    for i in reversed(range(len(pc.call("ui.inspect")["session"]["documents"]))):
        pc.run("file.close", {"document": i, "save": False})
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
    lid = pc.state().active_layer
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
