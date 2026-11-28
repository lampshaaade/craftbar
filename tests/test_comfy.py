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


def test_ensure_running_starts_comfy_only_once(monkeypatch):
    import threading
    import assistant.comfy as cm
    started = []
    state = {"up": False}
    monkeypatch.setattr(cm.subprocess, "Popen", lambda *a, **k: (started.append(1), threading.Timer(0.5, lambda: state.update(up=True)).start()))
    monkeypatch.setattr(cm.os, "makedirs", lambda *a, **k: None)
    monkeypatch.setattr("builtins.open", lambda *a, **k: None)
    c = ComfyClient()
    monkeypatch.setattr(c, "alive", lambda: state["up"])
    ts = [threading.Thread(target=c.ensure_running, kwargs={"timeout": 5}) for _ in range(3)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(started) == 1


def test_lost_websocket_is_reported_as_comfy_unavailable(monkeypatch):
    import assistant.comfy as cm

    class WS:
        def recv(self):
            raise cm.websocket.WebSocketConnectionClosedException("Connection to remote host was lost.")

        def close(self):
            pass

    monkeypatch.setattr(cm.websocket, "create_connection", lambda *a, **k: WS())
    c = ComfyClient()
    monkeypatch.setattr(c, "_json", lambda path, data=None: {"prompt_id": "p"})
    with pytest.raises(ComfyUnavailable):
        c.run({})
