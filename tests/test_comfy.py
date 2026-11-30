import pytest
from PIL import Image

from craftbar.comfy import ComfyClient, ComfyError, ComfyUnavailable
from craftbar.config import ComfySettings


def test_comfy_unreachable_raises_clear_error():
    c = ComfyClient(url="http://127.0.0.1:1", autostart=False, settings=ComfySettings())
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
    import craftbar.comfy as cm
    started = []
    state = {"up": False}
    monkeypatch.setattr(cm.subprocess, "Popen", lambda *a, **k: (started.append(1), threading.Timer(0.5, lambda: state.update(up=True)).start()))
    monkeypatch.setattr(cm.os, "makedirs", lambda *a, **k: None)
    monkeypatch.setattr("builtins.open", lambda *a, **k: None)
    c = ComfyClient(settings=ComfySettings())   # portable, whatever the local config.toml says
    monkeypatch.setattr(c, "alive", lambda: state["up"])
    ts = [threading.Thread(target=c.ensure_running, kwargs={"timeout": 5}) for _ in range(3)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(started) == 1


def test_lost_websocket_is_reported_as_comfy_unavailable(monkeypatch):
    import craftbar.comfy as cm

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


def _scripted(monkeypatch, msgs, history=None):
    import json as _json
    import craftbar.comfy as cm

    class WS:
        def __init__(self):
            self.q = [_json.dumps(m) for m in msgs]

        def recv(self):
            return self.q.pop(0)

        def close(self):
            pass

    monkeypatch.setattr(cm.websocket, "create_connection", lambda *a, **k: WS())
    c = ComfyClient(autostart=False)
    calls = []

    def fake_json(path, data=None):
        calls.append((path, data))
        if path == "/prompt":
            return {"prompt_id": "p"}
        if path.startswith("/history"):
            return {"p": {"status": {"status_str": "success"}, "outputs": {}}}
        if path == "/system_stats":
            return history
        return {}
    monkeypatch.setattr(c, "_json", fake_json)
    return c, calls


def test_run_reports_when_the_work_actually_starts(monkeypatch):
    """Nodes without a percentage (matting) must still move the bar off 'Démarrage de l'IA'."""
    c, _ = _scripted(monkeypatch, [{"type": "execution_start", "data": {"prompt_id": "p"}},
                                   {"type": "executing", "data": {"prompt_id": "p", "node": "3"}},
                                   {"type": "execution_success", "data": {"prompt_id": "p"}}])
    seen = []
    c.run({"1": {}}, on_progress=seen.append)
    assert seen and seen[0] == 0.0


def test_make_room_unloads_models_only_when_vram_is_short(monkeypatch):
    import craftbar.comfy as cm
    stats = {"devices": [{"vram_free": 1.5e9, "vram_total": 10e9}]}
    c, calls = _scripted(monkeypatch, [], history=stats)
    posted = []

    class Empty:                      # the real /free answers with an empty body
        def read(self):
            return b""
    monkeypatch.setattr(cm.urllib.request, "urlopen", lambda req, timeout=0: (posted.append(req.full_url), Empty())[1])
    c.make_room(4)
    assert posted and posted[0].endswith("/free")
    stats["devices"][0]["vram_free"] = 6e9
    posted.clear()
    c.make_room(4)
    assert not posted


NETSTAT = """
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       1204
  TCP    127.0.0.1:8188         0.0.0.0:0              LISTENING       21912
  TCP    127.0.0.1:8188         127.0.0.1:50211        ESTABLISHED     21912
  TCP    127.0.0.1:50211        127.0.0.1:8188         ESTABLISHED     9412
  TCP    127.0.0.1:81880        0.0.0.0:0              LISTENING       777
  TCP    [::1]:8188             [::]:0                 LISTENING       21913
"""


def test_listening_pids_finds_only_the_server_on_that_port():
    from craftbar.comfy import listening_pids
    assert listening_pids(NETSTAT, 8188) == {21912, 21913}
    assert listening_pids(NETSTAT, 9999) == set()


def test_stop_kills_the_process_listening_on_comfyui_port():
    killed = []
    c = ComfyClient(url="http://127.0.0.1:8188", autostart=False)
    c.alive = lambda: False
    c.stop(netstat=lambda: NETSTAT, kill=killed.append, timeout=0)
    assert sorted(killed) == [21912, 21913]


def test_restart_stops_then_starts_again():
    order = []
    c = ComfyClient(url="http://127.0.0.1:8188", autostart=False)
    c.stop = lambda **kw: order.append("stop")
    c.ensure_running = lambda timeout=180: order.append("start")
    c.restart()
    assert order == ["stop", "start"]


MAIN = "ComfyUI" + chr(92) + "main.py"


class FakeProc:
    def __init__(self, pid):
        self.pid = pid

    def poll(self):
        return None


def _desktop_client(tmp_path, processes):
    from craftbar.config import ComfySettings
    from tests.test_desktop import _setup
    inst, cfg = _setup(tmp_path)
    launched = []

    def popen(cmd, **kw):
        launched.append((cmd, kw))
        return FakeProc(4242)
    c = ComfyClient(settings=ComfySettings(mode="desktop", install_id=inst["id"]), processes=lambda: processes,
                    popen=popen, desktop_config=cfg)
    return c, inst, launched


def test_desktop_open_is_used_without_launching(tmp_path):
    from craftbar import desktop
    c, inst, launched = _desktop_client(tmp_path, [])
    d = desktop.load_install(inst["id"], c.desktop_config)
    c._processes = lambda: [(7, f"{d.python} -s {MAIN} --port 8189", 1)]
    c.alive = lambda: c.url.endswith(":8189")
    c.ensure_running(timeout=1)
    assert c.url == "http://127.0.0.1:8189" and c.owned is False and launched == []


def test_desktop_closed_is_launched_hidden(tmp_path):
    import subprocess
    c, inst, launched = _desktop_client(tmp_path, [])
    state = {"up": False}
    c.alive = lambda: state["up"]
    real_popen = c._popen

    def popen(cmd, **kw):
        state["up"] = True
        return real_popen(cmd, **kw)
    c._popen = popen
    c.ensure_running(timeout=3)
    cmd, kw = launched[0]
    assert cmd[1:3] == ["-s", MAIN] and cmd[-2:] == ["--port", "8188"]
    assert kw["creationflags"] == subprocess.CREATE_NO_WINDOW and str(kw["cwd"]) == inst["installPath"]
    assert c.owned is True and c.url == "http://127.0.0.1:8188"


def test_stop_and_restart_never_touch_desktop(tmp_path):
    c, _, _ = _desktop_client(tmp_path, [])
    c.owned = False
    killed = []
    c.stop(netstat=lambda: NETSTAT, kill=killed.append, timeout=0)
    assert killed == []
    with pytest.raises(ComfyError, match="Comfy Desktop"):
        c.restart()


def test_adopt_switches_to_desktop(tmp_path):
    from craftbar import desktop
    c, inst, _ = _desktop_client(tmp_path, [])
    d = desktop.load_install(inst["id"], c.desktop_config)
    c.owned, c._proc = True, FakeProc(100)
    stops = []
    c.stop = lambda **kw: stops.append(c.url)
    line = f"{d.python} -s {MAIN}"
    c._processes = lambda: [(100, line + " --port 8188", 1), (101, line + " --port 8188", 100),
                            (300, line + " --enable-manager --port 8189", 299)]
    assert c.adopt_desktop_if_open() is True
    assert stops == ["http://127.0.0.1:8188"] and c.url == "http://127.0.0.1:8189" and c.owned is False
    assert c.adopt_desktop_if_open() is False          # already on Desktop's


def test_check_compat_messages(tmp_path):
    c = ComfyClient(autostart=False)
    answers = {"/system_stats": {"system": {"comfyui_version": "0.42.1"}}, "/object_info/CraftBar_RemoveBackgroundHR": {}}
    c._json = lambda path, data=None: answers[path]
    assert "0.46" in c.check_compat()
    answers["/system_stats"] = {"system": {"comfyui_version": "0.46.4"}}
    assert "nœuds de CraftBar" in c.check_compat()
    answers["/object_info/CraftBar_RemoveBackgroundHR"] = {"CraftBar_RemoveBackgroundHR": {}}
    assert c.check_compat() is None


def test_missing_model_gives_a_clear_message():
    """ComfyUI refuses a prompt naming a model it cannot see: say which model, not the raw JSON."""
    import io
    import json
    import urllib.error
    body = {"error": {"type": "prompt_outputs_failed_validation", "message": "Prompt outputs failed validation"},
            "node_errors": {"2": {"errors": [{"type": "value_not_in_list", "message": "Value not in list",
                                              "details": "bg_removal_name: 'birefnet_hr_matting.safetensors' not in []"}],
                                  "class_type": "LoadBackgroundRemovalModel"}}}
    raw = json.dumps(body).encode()

    def fail(*a, **kw):
        raise urllib.error.HTTPError("http://x/prompt", 400, "Bad Request", {}, io.BytesIO(raw))
    c = ComfyClient(autostart=False)
    import craftbar.comfy as cm
    old = cm.urllib.request.urlopen
    cm.urllib.request.urlopen = fail
    try:
        with pytest.raises(ComfyError) as e:
            c._json("/prompt", {"prompt": {}})
    finally:
        cm.urllib.request.urlopen = old
    assert "birefnet_hr_matting.safetensors" in str(e.value) and "Modèle introuvable" in str(e.value)
