import json

import pytest
from PIL import Image

from craftbar import prompts, workflows
from craftbar.config import PATHS

FILL_TXT = ("In the masked area, add: un voilier. Match the lighting, perspective, colours and grain "
            "of the surrounding image.")
FILL_EMPTY = ("Remove the content of the masked area and reconstruct the background so it blends "
              "seamlessly with its surroundings.")
EXP_TXT = ("Extend the image outward into the empty area, adding: a beach. Continue the scene seamlessly "
           "with consistent lighting, perspective and style.")
EXP_EMPTY = ("Extend the image outward into the empty area, continuing the scene seamlessly with "
             "consistent lighting, perspective and style.")


def test_fill_prompt_with_text():
    assert prompts.fill_prompt("  un voilier ") == FILL_TXT


def test_fill_prompt_empty():
    assert prompts.fill_prompt("   ") == FILL_EMPTY
    assert prompts.fill_prompt("") == FILL_EMPTY


def test_expand_prompt_with_text():
    assert prompts.expand_prompt("a beach") == EXP_TXT


def test_expand_prompt_empty():
    assert prompts.expand_prompt(" ") == EXP_EMPTY


def test_generate_prompt():
    assert prompts.generate_prompt("  a lighthouse ") == "a lighthouse"


VALUES = {
    "birefnet_mask": dict(IMAGE="a.png"),
    "matte_hr": dict(IMAGE="a.png"),
    "matte_hr_vitmatte": dict(IMAGE="a.png"),
    "sam3_mask": dict(IMAGE="a.png", PROMPT="cat"),
    "qwen_t2i": dict(PROMPT="x", SEED=1, W=1024, H=768),
    "qwen_fill": dict(IMAGE="a.png", REF="r.png", MASK="m.png", PROMPT="x", SEED=2),
    "qwen_refine": dict(IMAGE="a.png", REF="r.png", MASK="m.png", PROMPT="x", SEED=2, SIGMAS="0.4, 0"),
}


@pytest.mark.parametrize("name", list(VALUES))
def test_build_replaces_all_placeholders(name):
    wf = workflows.build(name, **VALUES[name])
    s = json.dumps(wf)
    assert "$" not in s
    assert all("class_type" in n for n in wf.values())


def test_build_keeps_types():
    wf = workflows.build("qwen_t2i", **VALUES["qwen_t2i"])
    lat = next(n for n in wf.values() if n["class_type"] == "EmptyLatentImage")
    assert lat["inputs"]["width"] == 1024 and isinstance(lat["inputs"]["width"], int)


def test_build_missing_value_raises():
    with pytest.raises(KeyError):
        workflows.build("qwen_t2i", PROMPT="x", SEED=1, W=512)


@pytest.mark.live
@pytest.mark.parametrize("name", list(VALUES))
def test_live_each_workflow_runs(name):
    import numpy as np
    from pathlib import Path
    from craftbar.comfy import ComfyClient
    c = ComfyClient()
    cat = Image.open(Path(__file__).parent / "fixtures" / "cat.png").convert("RGB")
    v = dict(VALUES[name])
    if "IMAGE" in v:
        v["IMAGE"] = c.upload(cat, "live_cat.png")
    if "MASK" in v:
        m = Image.new("L", cat.size, 0)
        m.paste(255, (40, 720, 360, 900))  # the blue bowl
        v["MASK"] = c.upload(m, "live_mask.png")
        ref = cat.copy()
        ref.paste((128, 128, 128), (40, 720, 360, 900))
        v["REF"] = c.upload(ref, "live_ref.png")
    out = c.run(workflows.build(name, **v))
    assert len(out) >= 1
    a = np.asarray(out[0].convert("L"), dtype=np.float32) / 255
    if name == "birefnet_mask":
        assert a.mean() > 0.05
    elif name == "sam3_mask":
        assert a.max() > 0.5
    elif name == "qwen_t2i":
        assert out[0].size == (1024, 768)
    else:
        assert out[0].size[0] >= 512
        out[0].save(PATHS.outputs / "live_fill_check.png")


def test_background_prompt_is_an_edit_instruction():
    """A description ("the background only") makes Qwen redraw the subject; "remove it" does not."""
    t = prompts.background_prompt("  une plage ")
    assert t.startswith("Remove the main subject") and "une plage." in t and "no people" in t


def test_build_maps_model_names():
    mapping = {"birefnet_hr_matting.safetensors": "craftbar/birefnet_hr_matting.safetensors"}
    loader = lambda wf: next(n for n in wf.values() if n["class_type"] == "LoadBackgroundRemovalModel")
    wf = workflows.build("matte_hr", model_names=mapping, IMAGE="x.png")
    assert loader(wf)["inputs"]["bg_removal_name"] == "craftbar/birefnet_hr_matting.safetensors"
    wf = workflows.build("matte_hr", model_names={}, IMAGE="x.png")
    assert loader(wf)["inputs"]["bg_removal_name"] == "birefnet_hr_matting.safetensors"
