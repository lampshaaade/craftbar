import pytest
from PIL import Image

from assistant.comfy import ComfyClient, ComfyError, ComfyUnavailable


def test_comfy_unreachable_raises_clear_error():
    c = ComfyClient(url="http://127.0.0.1:1", autostart=False)
    with pytest.raises(ComfyUnavailable, match="ComfyUI"):
        c.ensure_running(timeout=1)


@pytest.mark.live
def test_live_run_trivial():
    c = ComfyClient()
    c.ensure_running()
    prompt = {
        "1": {"class_type": "EmptyImage", "inputs": {"width": 64, "height": 64, "batch_size": 1, "color": 0}},
        "2": {"class_type": "PreviewImage", "inputs": {"images": ["1", 0]}},
    }
    seen = []
    out = c.run(prompt, on_progress=seen.append)
    assert len(out) == 1 and out[0].size == (64, 64)


@pytest.mark.live
def test_live_upload_and_error():
    c = ComfyClient()
    name = c.upload(Image.new("RGB", (32, 32), (255, 0, 0)), "t.png")
    prompt = {
        "1": {"class_type": "LoadImage", "inputs": {"image": name}},
        "2": {"class_type": "ImageScale", "inputs": {"image": ["1", 0], "upscale_method": "nope",
                                                     "width": 8, "height": 8, "crop": "disabled"}},
        "3": {"class_type": "PreviewImage", "inputs": {"images": ["2", 0]}},
    }
    with pytest.raises(ComfyError):
        c.run(prompt)
