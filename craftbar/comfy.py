"""ComfyUI client: headless start, upload, run with progress, fetch results, interrupt."""
from __future__ import annotations

import io
import json
import re
import os
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Callable

import websocket
from PIL import Image

from . import desktop
from .config import COMFY, PATHS

COMFY_DIR = str(PATHS.comfy)
LOG_DIR = str(PATHS.logs)
OUTPUT_DIR = str(PATHS.outputs)
COMFY_LOG = str(PATHS.logs / "comfyui.log")


class ComfyUnavailable(RuntimeError):
    pass


def listening_pids(netstat_text: str, port: int) -> set[int]:
    """PIDs listening on `port` in `netstat -ano` output (IPv4 and IPv6)."""
    pids = set()
    for line in netstat_text.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0] == "TCP" and parts[3] == "LISTENING" and parts[1].rsplit(":", 1)[-1] == str(port):
            pids.add(int(parts[4]))
    return pids


def _netstat() -> str:
    return subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, errors="replace",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout +         subprocess.run(["netstat", "-ano", "-p", "TCPv6"], capture_output=True, text=True, errors="replace",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout


def _kill(pid: int) -> None:
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class ComfyError(RuntimeError):
    pass


def validation_message(text: str) -> str | None:
    """A prompt ComfyUI refused because a model file is not in its lists: which one, in plain words."""
    try:
        body = json.loads(text)
    except ValueError:
        return None
    for node in (body.get("node_errors") or {}).values():
        for err in node.get("errors", []):
            if err.get("type") == "value_not_in_list":
                m = re.search(r"'([^']+)' not in", err.get("details", ""))
                if m:
                    return (f"Modèle introuvable dans ComfyUI : {m.group(1)} (relancez l'installation de CraftBar "
                            "pour le télécharger)")
    return None


class ComfyClient:
    def __init__(self, url: str = "http://127.0.0.1:8188", autostart: bool = True, settings=None,
                 processes=None, popen=subprocess.Popen, desktop_config=None):
        self.url = url.rstrip("/")
        self._home = self.url            # where the bar's own ComfyUI listens
        self.settings = settings if settings is not None else COMFY
        self._processes = processes or desktop.python_processes
        self._popen = popen
        self.desktop_config = Path(desktop_config) if desktop_config else desktop.DEFAULT_CONFIG_DIR
        self.owned = True                # False: the server at self.url is Desktop's, the bar never stops it
        self._proc = None
        self.autostart = autostart
        self.client_id = uuid.uuid4().hex
        self._start_lock = threading.Lock()  # the startup thread and a first click must not both start it
        self.cancel_requested = False

    # ---- server -------------------------------------------------------------
    def alive(self) -> bool:
        try:
            urllib.request.urlopen(self.url + "/system_stats", timeout=2).read()
            return True
        except (urllib.error.URLError, OSError):
            return False

    def ensure_running(self, timeout: float = 120) -> None:
        with self._start_lock:
            self._ensure_running(timeout)

    def _ensure_running(self, timeout):
        if self.alive():
            return
        if self.settings.mode == "desktop":
            self._ensure_desktop(timeout)
            return
        if self.autostart:
            os.makedirs(LOG_DIR, exist_ok=True)
            log = open(os.path.join(LOG_DIR, "comfyui.log"), "ab")
            subprocess.Popen(
                [os.path.join(COMFY_DIR, "python_embeded", "python.exe"), "-s", r"ComfyUI\main.py",
                 "--windows-standalone-build", "--output-directory", OUTPUT_DIR],
                cwd=COMFY_DIR, stdout=log, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.alive():
                return
            time.sleep(1)
        raise ComfyUnavailable(f"ComfyUI ne répond pas (voir {COMFY_LOG})")

    def stop(self, netstat=_netstat, kill=_kill, timeout: float = 15) -> None:
        """Stop the ComfyUI server on this port, whoever started it (its process tree: nothing else).
        Never one the bar does not own (ComfyUI Desktop open by the user)."""
        if not self.owned:
            return
        port = urllib.parse.urlsplit(self.url).port or 80
        for pid in listening_pids(netstat(), port):
            kill(pid)
        t0 = time.time()
        while time.time() - t0 < timeout and self.alive():
            time.sleep(0.5)

    def restart(self, timeout: float = 180) -> None:
        """Stop then start ComfyUI (a fresh process: cancels a stuck job, reloads the custom nodes)."""
        if not self.owned:
            raise ComfyError("ComfyUI Desktop est ouvert : redémarrez-le depuis Comfy Desktop")
        with self._start_lock:
            self.stop()
        self.ensure_running(timeout=timeout)

    # ---- ComfyUI Desktop ------------------------------------------------------
    def _desktop_install(self):
        inst = desktop.load_install(self.settings.install_id, self.desktop_config)
        if inst is None:
            raise ComfyUnavailable("ComfyUI Desktop introuvable : relancez l'installation de CraftBar "
                                   "pour choisir un ComfyUI")
        return inst

    def _own_pids(self) -> set[int]:
        p = self._proc
        return {p.pid} if p is not None and p.poll() is None else set()

    def _ensure_desktop(self, timeout):
        """Desktop already open: use its server, never start a second ComfyUI. Else start its ComfyUI
        hidden (Desktop's own command line) on the bar's port."""
        inst = self._desktop_install()
        port = desktop.running_server_port(inst, self._processes(), exclude=self._own_pids())
        if port is not None:
            self.url, self.owned = f"http://127.0.0.1:{port}", False
        else:
            self.url, self.owned = self._home, True
            if self.autostart and not self.alive():
                cmd, cwd = desktop.server_command(inst, urllib.parse.urlsplit(self._home).port or 8188,
                                                  self.settings.extra_model_paths, self.desktop_config)
                os.makedirs(LOG_DIR, exist_ok=True)
                log = open(os.path.join(LOG_DIR, "comfyui.log"), "ab")
                self._proc = self._popen(cmd, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.alive():
                return
            time.sleep(1)
        raise ComfyUnavailable(f"ComfyUI ne répond pas (voir {COMFY_LOG})")

    def adopt_desktop_if_open(self) -> bool:
        """Desktop opened while the bar's hidden ComfyUI runs: stop ours and use Desktop's (two ComfyUI
        would not fit in VRAM). True when the bar switched."""
        if self.settings.mode != "desktop" or not self.owned:
            return False
        inst = desktop.load_install(self.settings.install_id, self.desktop_config)
        if inst is None:
            return False
        port = desktop.running_server_port(inst, self._processes(), exclude=self._own_pids())
        if port is None:
            return False
        self.stop()
        self.url, self.owned, self._proc = f"http://127.0.0.1:{port}", False, None
        return True

    def check_compat(self) -> str | None:
        """A message when this ComfyUI cannot run the bar (too old, CraftBar's nodes not loaded)."""
        try:
            version = self._json("/system_stats").get("system", {}).get("comfyui_version", "")
            if not desktop.version_ok(version):
                where = " dans Comfy Desktop" if self.settings.mode == "desktop" else ""
                return f"ComfyUI {version} est trop ancien pour CraftBar : mettez-le à jour{where} (0.46 minimum)."
            if not self._json("/object_info/CraftBar_RemoveBackgroundHR"):
                return "Les nœuds de CraftBar ne sont pas chargés dans ComfyUI : relancez ComfyUI."
        except (ComfyError, ComfyUnavailable, AttributeError):
            return None
        return None

    # ---- api ------------------------------------------------------------------
    def _json(self, path, data=None):
        req = urllib.request.Request(self.url + path, data=json.dumps(data).encode() if data is not None else None,
                                     headers={"Content-Type": "application/json"})
        try:
            return json.load(urllib.request.urlopen(req, timeout=30))
        except urllib.error.HTTPError as e:
            text = e.read().decode(errors="replace")
            raise ComfyError(validation_message(text) or text[:500]) from e
        except (urllib.error.URLError, OSError) as e:
            raise ComfyUnavailable("ComfyUI ne répond pas") from e

    def upload(self, img: Image.Image, name: str) -> str:
        buf = io.BytesIO()
        img.save(buf, "PNG")
        boundary = uuid.uuid4().hex
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{name}\"\r\n"
                f"Content-Type: image/png\r\n\r\n").encode() + buf.getvalue() + \
               (f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue"
                f"\r\n--{boundary}--\r\n").encode()
        req = urllib.request.Request(self.url + "/upload/image", data=body,
                                     headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        try:
            r = json.load(urllib.request.urlopen(req, timeout=60))
        except (urllib.error.URLError, OSError) as e:
            raise ComfyUnavailable("ComfyUI ne répond pas") from e
        return f"{r['subfolder']}/{r['name']}" if r.get("subfolder") else r["name"]

    def make_room(self, gb: float) -> None:
        """Unload ComfyUI's cached models when less than `gb` of VRAM is free: a big job that does not
        fit spills into shared system memory on Windows and runs ~10x slower."""
        try:
            dev = self._json("/system_stats")["devices"][0]
        except (ComfyError, ComfyUnavailable, KeyError, IndexError, TypeError):
            return
        if dev.get("vram_free", 0) < gb * 1e9:
            req = urllib.request.Request(self.url + "/free", headers={"Content-Type": "application/json"},
                                         data=json.dumps({"unload_models": True, "free_memory": True}).encode())
            try:   # answers with an empty body; a failure here must never stop the action itself
                urllib.request.urlopen(req, timeout=30).read()
            except (urllib.error.URLError, OSError):
                pass

    def run(self, prompt: dict, on_progress: Callable[[float], None] | None = None) -> list[Image.Image]:
        self.cancel_requested = False
        try:
            return self._run(prompt, on_progress)
        except (websocket.WebSocketException, OSError) as e:  # ComfyUI died or was closed mid-run
            if self.cancel_requested:   # stopped on purpose to end a job that ignored the interrupt
                raise ComfyError("Annulé") from e
            raise ComfyUnavailable(f"La connexion à ComfyUI a été perdue (voir {COMFY_LOG})") from e

    def _run(self, prompt, on_progress):
        ws = websocket.create_connection(f"{self.url.replace('http', 'ws', 1)}/ws?clientId={self.client_id}",
                                         timeout=600)
        try:
            pid = self._json("/prompt", {"prompt": prompt, "client_id": self.client_id})["prompt_id"]
            while True:
                msg = ws.recv()
                if not isinstance(msg, str):
                    continue
                m = json.loads(msg)
                t, d = m.get("type"), m.get("data", {})
                if d.get("prompt_id") not in (None, pid):
                    continue
                if t == "execution_start" and on_progress:
                    on_progress(0.0)   # queued -> working: the bar shows the step's own label
                elif t == "progress" and on_progress and d.get("max"):
                    on_progress(d["value"] / d["max"])
                elif t == "execution_error":
                    raise ComfyError(f"{d.get('node_type')}: {d.get('exception_message', '').strip()}")
                elif t == "execution_interrupted":
                    raise ComfyError("Annulé")
                elif t == "executing" and d.get("node") is None:
                    break
                elif t == "execution_success":
                    break
        finally:
            ws.close()
        hist = self._json(f"/history/{pid}")[pid]
        st = hist.get("status", {})
        if st.get("status_str") == "error":
            msgs = [x[1] for x in st.get("messages", []) if x[0] == "execution_error"]
            raise ComfyError(msgs[0].get("exception_message", "erreur") if msgs else "erreur ComfyUI")
        images = []
        for out in hist["outputs"].values():
            for im in out.get("images", []):
                q = urllib.parse.urlencode({"filename": im["filename"], "subfolder": im["subfolder"], "type": im["type"]})
                data = urllib.request.urlopen(f"{self.url}/view?{q}", timeout=60).read()
                images.append(Image.open(io.BytesIO(data)).copy())
        return images

    def interrupt(self) -> None:
        self.cancel_requested = True
        try:
            self._json("/interrupt", {})
        except (ComfyError, ComfyUnavailable):
            pass
