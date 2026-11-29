import json
import socket
import threading

import pytest

from assistant.pc import PhotoCraft, PhotoCraftUnavailable, estimate_canvas_area, image_rect_from_view


class FakeServer:
    """Line-JSON server: answers auth, echoes engine.execute, errors on 'boom'."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen()
        self.port = self.sock.getsockname()[1]
        self.conns = []
        self.calls = []
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            self.conns.append(c)
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        rf = c.makefile("r", encoding="utf-8", newline="\n")
        try:
            for line in rf:
                req = json.loads(line)
                self.calls.append(req["method"])
                if req["method"] == "boom":
                    rep = {"id": req["id"], "ok": False, "error": "kaboom"}
                else:
                    rep = {"id": req["id"], "ok": True, "result": req.get("params")}
                c.sendall((json.dumps(rep) + "\n").encode())
        except (OSError, ValueError):
            pass

    def drop_all(self):
        for c in self.conns:
            c.shutdown(socket.SHUT_RDWR)
            c.close()
        self.conns.clear()


@pytest.fixture
def server(tmp_path):
    s = FakeServer()
    tok = tmp_path / "control.token"
    tok.write_text("secret")
    yield s, tok
    s.sock.close()


def test_auth_and_call(server):
    s, tok = server
    pc = PhotoCraft(port=s.port, token_file=str(tok))
    assert pc.run("select.all", {"x": 1}) == {"command": "select.all", "params": {"x": 1}}
    assert s.calls[:2] == ["auth", "engine.execute"]


def test_error_reply_raises(server):
    s, tok = server
    pc = PhotoCraft(port=s.port, token_file=str(tok))
    with pytest.raises(RuntimeError, match="kaboom"):
        pc.call("boom")


def test_client_reconnects_after_close(server):
    s, tok = server
    pc = PhotoCraft(port=s.port, token_file=str(tok))
    pc.call("ping")
    s.drop_all()
    # first call after the drop may fail; the client must recover on its own
    for _ in range(2):
        try:
            assert pc.call("ping", {"a": 1}) == {"a": 1}
            break
        except PhotoCraftUnavailable:
            pass
    else:
        pytest.fail("never reconnected")
    assert s.calls.count("auth") == 2


def test_unreachable_raises_french_message(tmp_path):
    tok = tmp_path / "t"
    tok.write_text("x")
    pc = PhotoCraft(port=1, token_file=str(tok))
    with pytest.raises(PhotoCraftUnavailable, match="PhotoCraft"):
        pc.call("ping")


def test_estimate_canvas_area():
    # client (100,50) size 1920x1000 -> inset left 48, top 88, right 320, bottom 28
    assert estimate_canvas_area((100, 50, 2020, 1050)) == (148, 138, 1700, 1022)


def test_image_rect_from_view():
    area = (0, 0, 1000, 800)          # centre (500, 400)
    view = {"center": [512, 512], "zoom": 0.5, "doc_size": [1024, 1024]}
    # doc (0,0) -> 500 - 512*0.5 = 244 ; doc 1024 -> 500 + 256 = 756
    assert image_rect_from_view(area, view, ppp=1.0) == (244, 144, 756, 656)


def test_reconnects_before_call_when_idle(server, monkeypatch):
    s, tok = server
    import assistant.pc as pcmod
    now = [1000.0]
    monkeypatch.setattr(pcmod.time, "monotonic", lambda: now[0])
    pc = PhotoCraft(port=s.port, token_file=str(tok))
    pc.call("ping")
    now[0] += 26  # PhotoCraft drops connections idle for 30 s
    pc.call("ping")
    assert s.calls.count("auth") == 2


def test_task_bar_rect_is_made_screen_relative():
    from assistant.pc import client_rect_to_screen
    # PhotoCraft reports the task bar in points from its window's client area
    assert client_rect_to_screen([703, 963, 929, 999], (156, 157, 2076, 1180), ppp=1.0) == (859, 1120, 1085, 1156)
    assert client_rect_to_screen(None, (0, 0, 10, 10), ppp=1.0) is None


def test_photocraft_window_is_matched_by_executable_not_title():
    from assistant.pc import is_photocraft_exe
    assert is_photocraft_exe(r"D:\Apps\PhotoCraft\photocraft.exe")
    assert not is_photocraft_exe(r"C:\Windows\explorer.exe")          # an Explorer window on the PhotoCraft folder
    assert not is_photocraft_exe(r"C:\Program Files\Mozilla Firefox\firefox.exe")
    assert not is_photocraft_exe(None)


def test_concurrent_calls_each_get_their_own_reply(server):
    s, tok = server
    pc = PhotoCraft(port=s.port, token_file=str(tok))
    pc.call("ping")
    errors = []

    def worker(tag):
        for i in range(60):
            r = pc.call("echo", {"tag": tag, "i": i})
            if r != {"tag": tag, "i": i}:
                errors.append((tag, i, r))

    ts = [threading.Thread(target=worker, args=(t,)) for t in "abc"]
    [t.start() for t in ts]
    [t.join(10) for t in ts]
    assert not errors


def test_find_document_by_ids(server, monkeypatch):
    s, tok = server
    pc = PhotoCraft(port=s.port, token_file=str(tok))
    docs = {0: [1, 2], 1: [5, 9]}
    monkeypatch.setattr(pc, "call", lambda m, p=None: {"session": {"documents": [{}, {}]}})
    monkeypatch.setattr(pc, "run", lambda c, p=None: {"layers": [{"id": i} for i in docs[p["document"]]]})
    assert pc.find_document_by_ids([42, 9]) == 1
    assert pc.find_document_by_ids([42]) is None


def test_layer_below(server, monkeypatch):
    s, tok = server
    pc = PhotoCraft(port=s.port, token_file=str(tok))
    layers = [{"id": 9}, {"id": 7}, {"id": 3}]          # PhotoCraft lists the top layer first
    monkeypatch.setattr(pc, "run", lambda c, p=None: {"layers": layers})
    assert pc.layer_below(0, 9) == 7
    assert pc.layer_below(0, 7) == 3
    assert pc.layer_below(0, 3) is None


def test_layer_below_skips_hidden_layers(server, monkeypatch):
    s, tok = server
    pc = PhotoCraft(port=s.port, token_file=str(tok))
    layers = [{"id": 9, "visible": True}, {"id": 7, "visible": False}, {"id": 3, "visible": True}]
    monkeypatch.setattr(pc, "run", lambda c, p=None: {"layers": layers})
    assert pc.layer_below(0, 9) == 3          # the hidden original under a cut-out is not "the background"


def test_the_bar_having_focus_counts_as_photocraft_in_front():
    """Clicking 'Générer' gives the bar the focus: PhotoCraft is still the app in use, the bar must
    stay visible (it used to hide right after 'Démarrage de l'IA')."""
    from assistant.pc import in_front
    assert in_front(fg_pid=10, photocraft_pid=10, bar_pid=99)
    assert in_front(fg_pid=99, photocraft_pid=10, bar_pid=99)
    assert not in_front(fg_pid=55, photocraft_pid=10, bar_pid=99)
    assert not in_front(fg_pid=99, photocraft_pid=None, bar_pid=99)   # no PhotoCraft: nothing to show over
