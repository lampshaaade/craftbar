"""Install-engine steps: code, Python environment, ComfyUI (+ configuration), PhotoCraft, models."""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

from tests.engine_server import serve
from tests.test_engine import ROOT, payload, run_engine, write_manifest

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell 5.1 only")

SEVEN_ZIP = ROOT / "installer" / "bin" / "7zr.exe"
needs_7zr = pytest.mark.skipif(not SEVEN_ZIP.exists(),
                               reason="installer\\bin\\7zr.exe missing (https://www.7-zip.org/a/7zr.exe)")


def make_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def make_7z(tmp_path, top: str, files: dict[str, bytes]) -> bytes:
    src = tmp_path / "7z-src"
    for name, data in files.items():
        p = src / top / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    archive = tmp_path / "archive.7z"
    subprocess.run([str(SEVEN_ZIP), "a", str(archive), top], cwd=src, check=True, capture_output=True)
    data = archive.read_bytes()
    shutil.rmtree(src)
    archive.unlink()
    return data


def code_component(url):
    return {"id": "craftbar", "label": "CraftBar", "kind": "code", "url": url, "size": 0, "sha256": "",
            "dest": "CraftBar"}


def sized(component, data):
    component["size"] = len(data)
    component["sha256"] = hashlib.sha256(data).hexdigest()
    return component


def photocraft_component(url, data, label="PhotoCraft 0.23.1"):
    return sized({"id": "photocraft", "label": label, "kind": "zip", "url": url, "dest": "PhotoCraft",
                  "marker": "photocraft.exe", "app": "photocraft"}, data)


def comfy_component(url, data):
    return sized({"id": "comfyui", "label": "ComfyUI 0.46.0", "kind": "7z", "url": url, "dest": "ComfyUI",
                  "marker": "python_embeded\\python.exe"}, data)


def model_component(url, data):
    return sized({"id": "sam", "label": "SAM 3.1", "kind": "file", "url": url,
                  "dest": "models\\checkpoints\\sam.safetensors"}, data)


CODE_FILES = {"pyproject.toml": b"[project]\nname = 'craftbar'\nversion = '0.1.0'\ndependencies = []\n",
              "craftbar/__init__.py": b"__version__ = '0.1.0'\n",
              "comfy_nodes/craftbar_nodes/__init__.py": b"# nodes\n"}


def test_code_update_keeps_venv_config_and_removes_old_files(tmp_path):
    code_zip = make_zip({"new.py": b"print('new')\n", "pkg/mod.py": b"x = 1\n"})
    base, stop = serve({"craftbar-0.1.0.zip": code_zip})
    try:
        root = tmp_path / "D"
        bar = root / "CraftBar"
        (bar / ".venv").mkdir(parents=True)
        (bar / ".venv" / "marker").write_text("venv", encoding="utf-8")
        (bar / "config.toml").write_text('root = "X:/AI"\n', encoding="utf-8")
        (bar / "old.py").write_text("old", encoding="utf-8")
        manifest = write_manifest(tmp_path, [code_component(f"{base}/craftbar-0.1.0.zip")])
        code, progress, items = run_engine(root, manifest, "-NoModels", "-Skip", "env")
    finally:
        stop()
    assert code == 0, progress
    assert (bar / "new.py").read_bytes() == b"print('new')\n"
    assert (bar / "pkg" / "mod.py").exists()
    assert (bar / ".venv" / "marker").read_text(encoding="utf-8") == "venv"
    assert (bar / "config.toml").read_text(encoding="utf-8") == 'root = "X:/AI"\n'
    assert not (bar / "old.py").exists()
    assert [(i[0], i[2]) for i in items] == [("craftbar", "done"), ("env", "skipped")]
    downloads = root / "downloads"
    assert not downloads.exists() or not list(downloads.iterdir())   # zip and temp folder removed


def test_zip_component_extracts_once(tmp_path):
    archive = make_zip({"photocraft.exe": b"exe", "res/data.txt": b"data"})
    base, stop = serve({"pc.zip": archive})
    try:
        root = tmp_path / "D"
        manifest = write_manifest(tmp_path, [photocraft_component(f"{base}/pc.zip", archive)])
        code, progress, items = run_engine(root, manifest)
        assert code == 0, progress
        assert (root / "PhotoCraft" / "photocraft.exe").read_bytes() == b"exe"
        assert (root / "PhotoCraft" / "res" / "data.txt").read_bytes() == b"data"
        assert (root / "PhotoCraft" / ".version").read_text(encoding="utf-8").strip() == "PhotoCraft 0.23.1"
        assert not (root / "downloads" / "pc.zip").exists()
        requests = len(stop.log)
        code, progress, items = run_engine(root, manifest)
        assert len(stop.log) == requests
    finally:
        stop()
    assert code == 0, progress
    assert items == [("photocraft", "PhotoCraft 0.23.1", "done")]


def test_zip_component_with_a_new_version_is_replaced(tmp_path):
    archive = make_zip({"photocraft.exe": b"new exe"})
    base, stop = serve({"pc.zip": archive})
    try:
        root = tmp_path / "D"
        (root / "PhotoCraft").mkdir(parents=True)
        (root / "PhotoCraft" / "photocraft.exe").write_bytes(b"old exe")
        (root / "PhotoCraft" / ".version").write_text("PhotoCraft 0.23.0", encoding="utf-8")
        (root / "PhotoCraft" / "PhotoCraftData").mkdir()
        (root / "PhotoCraft" / "PhotoCraftData" / "keep.txt").write_text("user data", encoding="utf-8")
        manifest = write_manifest(tmp_path, [photocraft_component(f"{base}/pc.zip", archive)])
        code, progress, _ = run_engine(root, manifest)
    finally:
        stop()
    assert code == 0, progress
    assert (root / "PhotoCraft" / "photocraft.exe").read_bytes() == b"new exe"
    assert (root / "PhotoCraft" / "PhotoCraftData" / "keep.txt").read_text(encoding="utf-8") == "user data"


def test_paths_with_spaces_and_accents(tmp_path):
    code_zip = make_zip({"new.py": b"ok\n"})
    model = payload(5_000)
    base, stop = serve({"craftbar-0.1.0.zip": code_zip, "sam.bin": model})
    try:
        root = tmp_path / "Mes Logiciels" / "CraftBar é"
        manifest = write_manifest(tmp_path, [code_component(f"{base}/craftbar-0.1.0.zip"),
                                             model_component(f"{base}/sam.bin", model)])
        code, progress, items = run_engine(root, manifest, "-Skip", "env")
    finally:
        stop()
    assert code == 0, progress
    assert (root / "CraftBar" / "new.py").read_bytes() == b"ok\n"
    assert (root / "models" / "checkpoints" / "sam.safetensors").read_bytes() == model


def _wait_gone(proc, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and proc.poll() is None:
        time.sleep(0.1)
    return proc.poll() is not None


def test_running_bar_is_stopped_before_the_code_is_replaced(tmp_path):
    code_zip = make_zip({"new.py": b"ok\n"})
    base, stop = serve({"craftbar-0.1.0.zip": code_zip})
    root = tmp_path / "D"
    python = getattr(sys, "_base_executable", sys.executable)
    bar = subprocess.Popen([python, "-c", "import time; time.sleep(60)", "craftbar.app", str(root)])
    try:
        manifest = write_manifest(tmp_path, [code_component(f"{base}/craftbar-0.1.0.zip")])
        code, progress, _ = run_engine(root, manifest, "-NoModels", "-Skip", "env")
        assert code == 0, progress
        assert _wait_gone(bar, 5)
    finally:
        stop()
        if bar.poll() is None:
            bar.kill()


def _copy_ping(dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(Path(os.environ["SystemRoot"]) / "System32" / "PING.EXE", dest)
    return dest


def test_only_this_installations_bar_and_comfyui_are_stopped(tmp_path):
    code_zip = make_zip({"new.py": b"ok\n"})
    base, stop = serve({"craftbar-0.1.0.zip": code_zip})
    root = tmp_path / "D"
    python = getattr(sys, "_base_executable", sys.executable)
    sleep = "import time; time.sleep(60)"
    comfy = root / "ComfyUI"
    started = {
        # stopped: ComfyUI of this root (python running its main.py, and an exe under it)
        "comfy_main": ([python, "-c", sleep, str(comfy / "ComfyUI" / "main.py")], True),
        "comfy_exe": ([str(_copy_ping(comfy / "python_embeded" / "helper.exe")), "-n", "60", "127.0.0.1"], True),
        # kept: the bar of another root
        "other_bar": ([python, "-c", sleep, "craftbar.app", str(tmp_path / "Other")], False),
        # kept: an exe in a sibling folder with a similar name
        "sibling": ([str(_copy_ping(tmp_path / "D2" / "ComfyUI" / "helper.exe")), "-n", "60", "127.0.0.1"], False),
        # kept: a program that merely has a ComfyUI file open (an editor, a viewer...)
        "editor": ([python, "-c", sleep, str(comfy / "ComfyUI" / "extra_model_paths.yaml")], False),
    }
    procs = {}
    try:
        for name, (cmd, _) in started.items():
            procs[name] = subprocess.Popen(cmd, stdout=subprocess.DEVNULL)
        time.sleep(0.5)
        manifest = write_manifest(tmp_path, [code_component(f"{base}/craftbar-0.1.0.zip")])
        code, progress, _ = run_engine(root, manifest, "-NoModels", "-Skip", "env")
        assert code == 0, progress
        for name, (_, killed) in started.items():
            if killed:
                assert _wait_gone(procs[name], 5), name
            else:
                assert procs[name].poll() is None, name
    finally:
        stop()
        for p in procs.values():
            if p.poll() is None:
                p.kill()
            p.wait()


def test_photocraft_open_asks_to_close(tmp_path):
    archive = make_zip({"photocraft.exe": b"new exe"})
    base, stop = serve({"pc.zip": archive})
    root = tmp_path / "D"
    pc = root / "PhotoCraft"
    pc.mkdir(parents=True)
    exe = pc / "photocraft.exe"
    shutil.copy(Path(os.environ["SystemRoot"]) / "System32" / "PING.EXE", exe)
    (pc / ".version").write_text("PhotoCraft 0.23.0", encoding="utf-8")
    running = subprocess.Popen([str(exe), "-n", "30", "127.0.0.1"], stdout=subprocess.DEVNULL)
    try:
        time.sleep(0.5)
        manifest = write_manifest(tmp_path, [photocraft_component(f"{base}/pc.zip", archive)])
        code, progress, items = run_engine(root, manifest)
        still_running = running.poll() is None
    finally:
        stop()
        running.kill()
        running.wait()
    assert code == 3, progress
    assert progress["state"] == "need_close_photocraft"
    message = progress["message"].lower()
    assert "photocraft" in message and "enregistr" in message and "ferm" in message
    assert still_running   # never closed for the user
    assert items == [("photocraft", "PhotoCraft 0.23.1", "pending")]
    assert exe.read_bytes() != b"new exe"


def _full_manifest(tmp_path, base, files):
    return {"version": "0.1.0", "min_installer": 1, "components": [
        code_component(f"{base}/craftbar-0.1.0.zip"),
        comfy_component(f"{base}/comfy.7z", files["comfy.7z"]),
        photocraft_component(f"{base}/pc.zip", files["pc.zip"]),
        model_component(f"{base}/sam.bin", files["sam.bin"]),
    ]}


@needs_7zr
def test_complete_install_rerun_downloads_nothing(tmp_path):
    files = {
        "craftbar-0.1.0.zip": make_zip(CODE_FILES),
        "comfy.7z": make_7z(tmp_path, "ComfyUI_windows_portable",
                            {"python_embeded/python.exe": b"py", "ComfyUI/main.py": b"main"}),
        "pc.zip": make_zip({"photocraft.exe": b"exe"}),
        "sam.bin": payload(20_000),
    }
    base, stop = serve(files)
    try:
        files["components.json"] = json.dumps(_full_manifest(tmp_path, base, files)).encode("utf-8")
        root = tmp_path / "D"
        args = ("-Skip", "env", "-SevenZip", SEVEN_ZIP)
        code, progress, items = run_engine(root, f"{base}/components.json", *args)
        assert code == 0, progress
        assert [(i[0], i[2]) for i in items] == [
            ("craftbar", "done"), ("env", "skipped"), ("comfyui", "done"), ("comfyui-config", "done"),
            ("photocraft", "done"), ("sam", "done")]
        assert (root / "ComfyUI" / "python_embeded" / "python.exe").read_bytes() == b"py"
        assert (root / "ComfyUI" / "ComfyUI" / "main.py").exists()
        assert (root / "ComfyUI" / "ComfyUI" / "extra_model_paths.yaml").exists()
        assert (root / "ComfyUI" / "ComfyUI" / "custom_nodes" / "craftbar_nodes" / "__init__.py").exists()
        assert (root / "PhotoCraft" / "photocraft.exe").exists()
        assert (root / "models" / "checkpoints" / "sam.safetensors").read_bytes() == files["sam.bin"]
        assert not list((root / "downloads").iterdir())
        stop.log.clear()
        start = time.monotonic()
        code, progress, items = run_engine(root, f"{base}/components.json", *args)
        elapsed = time.monotonic() - start
        log = list(stop.log)
    finally:
        stop()
    assert code == 0, progress
    assert log == [("GET", "/components.json", None)]
    assert elapsed < 10
    assert all(i[2] in ("done", "skipped") for i in items)


@needs_7zr
def test_7z_component_is_extracted_into_place(tmp_path):
    archive = make_7z(tmp_path, "ComfyUI_windows_portable",
                      {"python_embeded/python.exe": b"py", "ComfyUI/main.py": b"main", "README.txt": b"r"})
    base, stop = serve({"comfy.7z": archive})
    try:
        root = tmp_path / "D"
        manifest = write_manifest(tmp_path, [comfy_component(f"{base}/comfy.7z", archive)])
        code, progress, items = run_engine(root, manifest, "-SevenZip", SEVEN_ZIP, "-Skip", "comfyui-config")
    finally:
        stop()
    assert code == 0, progress
    assert (root / "ComfyUI" / "python_embeded" / "python.exe").read_bytes() == b"py"
    assert (root / "ComfyUI" / "README.txt").exists()
    assert not list((root / "downloads").iterdir())
    assert [(i[0], i[2]) for i in items] == [("comfyui", "done"), ("comfyui-config", "skipped")]


@needs_7zr
def test_7z_into_an_existing_dest_keeps_user_files(tmp_path):
    archive = make_7z(tmp_path, "ComfyUI_windows_portable",
                      {"python_embeded/python.exe": b"py", "ComfyUI/main.py": b"main"})
    base, stop = serve({"comfy.7z": archive})
    try:
        root = tmp_path / "D"
        inner = root / "ComfyUI" / "ComfyUI"
        (inner / "custom_nodes" / "x").mkdir(parents=True)
        (inner / "custom_nodes" / "x" / "keep.py").write_text("keep", encoding="utf-8")
        (inner / "user").mkdir()
        (inner / "user" / "keep.json").write_text("{}", encoding="utf-8")
        manifest = write_manifest(tmp_path, [comfy_component(f"{base}/comfy.7z", archive)])
        code, progress, _ = run_engine(root, manifest, "-SevenZip", SEVEN_ZIP, "-Skip", "comfyui-config")
    finally:
        stop()
    assert code == 0, progress
    assert (root / "ComfyUI" / "python_embeded" / "python.exe").read_bytes() == b"py"
    assert (inner / "main.py").read_bytes() == b"main"
    assert (inner / "custom_nodes" / "x" / "keep.py").read_text(encoding="utf-8") == "keep"
    assert (inner / "user" / "keep.json").read_text(encoding="utf-8") == "{}"


def test_7z_component_without_7zr_gives_a_clear_message(tmp_path):
    archive = b"not really a 7z"
    base, stop = serve({"comfy.7z": archive})
    try:
        root = tmp_path / "D"
        manifest = write_manifest(tmp_path, [comfy_component(f"{base}/comfy.7z", archive)])
        code, progress, _ = run_engine(root, manifest, "-SevenZip", tmp_path / "missing" / "7zr.exe")
    finally:
        stop()
    assert code == 1
    assert "7zr.exe" in progress["message"]


def _installed_comfy(root):
    (root / "ComfyUI" / "python_embeded").mkdir(parents=True)
    (root / "ComfyUI" / "python_embeded" / "python.exe").write_bytes(b"py")
    (root / "ComfyUI" / "ComfyUI" / "custom_nodes").mkdir(parents=True)
    nodes = root / "CraftBar" / "comfy_nodes" / "craftbar_nodes"
    nodes.mkdir(parents=True)
    (nodes / "__init__.py").write_text("# nodes", encoding="utf-8")


def test_comfyui_configuration(tmp_path):
    root = tmp_path / "Mon dossier é"
    _installed_comfy(root)
    stale = tmp_path / "old_nodes"
    stale.mkdir()
    (stale / "keep.py").write_text("keep", encoding="utf-8")
    link = root / "ComfyUI" / "ComfyUI" / "custom_nodes" / "craftbar_nodes"
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(stale)], check=True, capture_output=True)
    yaml = root / "ComfyUI" / "ComfyUI" / "extra_model_paths.yaml"
    yaml.write_text("someone: else\n", encoding="utf-8")
    manifest = write_manifest(tmp_path, [comfy_component("http://127.0.0.1:1/comfy.7z", b"x")])
    code, progress, items = run_engine(root, manifest)
    assert code == 0, progress
    assert [(i[0], i[2]) for i in items] == [("comfyui", "done"), ("comfyui-config", "done")]
    models = str(root / "models").replace("\\", "/")
    text = yaml.read_text(encoding="utf-8-sig")
    assert f"    base_path: {models}/\n" in text.replace("\r\n", "\n")
    assert "background_removal: background_removal/" in text
    assert (yaml.parent / "extra_model_paths.yaml.bak").read_text(encoding="utf-8") == "someone: else\n"
    assert (link / "__init__.py").exists()            # now points to the bar's nodes
    assert (stale / "keep.py").exists()                # the old target is untouched
    # a second run changes nothing
    before = yaml.read_bytes()
    code, progress, _ = run_engine(root, manifest)
    assert code == 0, progress
    assert yaml.read_bytes() == before


def test_comfyui_yaml_is_exactly_the_install_ps1_one(tmp_path):
    root = tmp_path / "D"
    _installed_comfy(root)
    manifest = write_manifest(tmp_path, [comfy_component("http://127.0.0.1:1/comfy.7z", b"x")])
    code, progress, _ = run_engine(root, manifest)
    assert code == 0, progress
    models = str(root / "models").replace("\\", "/")
    # LF inside (install.ps1 used a here-string), CRLF after the last line (Set-Content)
    expected = (
        "# Written by CraftBar's install.ps1: models live outside ComfyUI (they survive its updates).\n"
        "craftbar:\n"
        f"    base_path: {models}/\n"
        "    is_default: true\n"
        "    checkpoints: checkpoints/\n"
        "    diffusion_models: |\n"
        "        diffusion_models/\n"
        "        unet/\n"
        "    text_encoders: text_encoders/\n"
        "    clip: text_encoders/\n"
        "    vae: vae/\n"
        "    loras: loras/\n"
        "    upscale_models: upscale_models/\n"
        "    model_patches: model_patches/\n"
        "    background_removal: background_removal/\r\n"
    )
    raw = (root / "ComfyUI" / "ComfyUI" / "extra_model_paths.yaml").read_bytes()
    assert raw == b"\xef\xbb\xbf" + expected.encode("utf-8")


def test_skip_comfyui_skips_its_configuration(tmp_path):
    root = tmp_path / "D"
    manifest = write_manifest(tmp_path, [comfy_component("http://127.0.0.1:1/comfy.7z", b"x")])
    code, progress, items = run_engine(root, manifest, "-Skip", "comfyui")
    assert code == 0, progress
    assert [(i[0], i[2]) for i in items] == [("comfyui", "skipped"), ("comfyui-config", "skipped")]


def test_no_models_skips_model_files_only(tmp_path):
    archive = make_zip({"photocraft.exe": b"exe"})
    model = payload(1_000)
    base, stop = serve({"pc.zip": archive, "sam.bin": model})
    try:
        root = tmp_path / "D"
        manifest = write_manifest(tmp_path, [photocraft_component(f"{base}/pc.zip", archive),
                                             model_component(f"{base}/sam.bin", model)])
        code, progress, items = run_engine(root, manifest, "-NoModels")
    finally:
        stop()
    assert code == 0, progress
    assert [(i[0], i[2]) for i in items] == [("photocraft", "done"), ("sam", "skipped")]


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv not on PATH")
def test_python_environment_is_created_with_uv_under_the_root(tmp_path):
    code_zip = make_zip(CODE_FILES)
    base, stop = serve({"craftbar-0.1.0.zip": code_zip})
    try:
        root = tmp_path / "D"
        manifest = write_manifest(tmp_path, [code_component(f"{base}/craftbar-0.1.0.zip")])
        code, progress, items = run_engine(root, manifest, "-Uv", shutil.which("uv"), timeout=300)
    finally:
        stop()
    assert code == 0, progress
    assert [(i[0], i[2]) for i in items] == [("craftbar", "done"), ("env", "done")]
    assert (root / "CraftBar" / ".venv" / "Scripts" / "python.exe").exists()
    assert any((root / ".uv" / "python").iterdir())   # Python itself lives under the root, not on C:
    assert (root / ".uv" / "cache").is_dir()


def _comfy_archive(tmp_path):
    return make_7z(tmp_path, "ComfyUI_windows_portable", {"python_embeded/python.exe": b"py", "ComfyUI/main.py": b"#"})


@needs_7zr
def test_code_dir_is_the_junction_target_and_a_stale_link_is_repaired(tmp_path):
    archive = _comfy_archive(tmp_path)
    base, stop = serve({"c.7z": archive})
    try:
        root = tmp_path / "D"
        clone = tmp_path / "clone"
        (clone / "comfy_nodes" / "craftbar_nodes").mkdir(parents=True)
        moved = tmp_path / "moved"
        (moved / "comfy_nodes" / "craftbar_nodes").mkdir(parents=True)
        manifest = write_manifest(tmp_path, [comfy_component(f"{base}/c.7z", archive)])
        args = ("-NoModels", "-SevenZip", SEVEN_ZIP)
        code, progress, _ = run_engine(root, manifest, *args, "-CodeDir", clone)
        assert code == 0, progress
        link = root / "ComfyUI" / "ComfyUI" / "custom_nodes" / "craftbar_nodes"
        assert link.resolve() == (clone / "comfy_nodes" / "craftbar_nodes").resolve()
        # the clone moved: run again with the new folder, the link is repaired (old folder untouched)
        code, progress, _ = run_engine(root, manifest, *args, "-CodeDir", moved)
        assert code == 0, progress
        assert link.resolve() == (moved / "comfy_nodes" / "craftbar_nodes").resolve()
        assert (clone / "comfy_nodes" / "craftbar_nodes").is_dir()
    finally:
        stop()


def test_code_step_leaves_a_git_checkout_alone(tmp_path):
    code_zip = make_zip({"new.py": b"print('new')\n"})
    base, stop = serve({"craftbar-0.1.0.zip": code_zip})
    try:
        root = tmp_path / "D"
        bar = root / "CraftBar"
        (bar / ".git").mkdir(parents=True)
        (bar / "mine.py").write_text("work in progress", encoding="utf-8")
        manifest = write_manifest(tmp_path, [code_component(f"{base}/craftbar-0.1.0.zip")])
        code, progress, items = run_engine(root, manifest, "-NoModels", "-Skip", "env")
        requests = len(stop.log)
    finally:
        stop()
    assert code == 0, progress
    assert requests == 0                       # nothing downloaded
    assert (bar / "mine.py").read_text(encoding="utf-8") == "work in progress"
    assert not (bar / "new.py").exists()
    assert "code mirror skipped" in (root / "logs" / "install.log").read_text(encoding="utf-8")
    assert [(i[0], i[2]) for i in items] == [("craftbar", "done"), ("env", "skipped")]


def _fake_uv(tmp_path):
    """A uv stand-in that records its arguments (one call per line)."""
    record = tmp_path / "uv-args.txt"
    uv = tmp_path / "fake-uv.cmd"
    uv.write_text(f'@echo %*>>"{record}"\r\n@exit /b 0\r\n', encoding="ascii")
    return uv, record


@pytest.mark.parametrize("with_lock", [True, False])
def test_python_environment_installs_from_the_lock_when_present(tmp_path, with_lock):
    root = tmp_path / "D"
    bar = root / "CraftBar"
    (bar / ".venv" / "Scripts").mkdir(parents=True)
    (bar / ".venv" / "Scripts" / "python.exe").write_bytes(b"")   # existing venv: no "uv venv" call
    (bar / "pyproject.toml").write_bytes(CODE_FILES["pyproject.toml"])
    (bar / ".version").write_text("0.1.0", encoding="utf-8")       # code step: already present
    if with_lock:
        (bar / "requirements.lock").write_text("# pinned\n", encoding="utf-8")
    uv, record = _fake_uv(tmp_path)
    manifest = write_manifest(tmp_path, [code_component("http://127.0.0.1:9/unused.zip")])
    code, progress, items = run_engine(root, manifest, "-Uv", str(uv))
    assert code == 0, progress
    args = record.read_text(encoding="utf-8", errors="replace")
    assert "pip install" in args
    if with_lock:
        assert "requirements.lock" in args and "--require-hashes" in args
        assert "pyproject.toml" not in args
    else:
        assert "pyproject.toml" in args and "--require-hashes" not in args


def _pe(subsystem: int, tag: bytes) -> bytes:
    """A minimal PE header: just enough for the engine to read the subsystem (2 GUI, 3 console)."""
    b = bytearray(512)
    b[0:2] = b"MZ"
    b[0x3C:0x40] = (0x80).to_bytes(4, "little")
    b[0x80:0x84] = b"PE\0\0"
    b[0x80 + 24 + 68:0x80 + 24 + 70] = subsystem.to_bytes(2, "little")
    return bytes(b) + tag


def test_python_environment_gets_a_windowless_pythonw(tmp_path):
    """uv makes pythonw.exe a console launcher (a terminal opens with the bar): it is replaced by the base
    Python's own pythonw.exe and its DLLs, which run the venv without a window."""
    root = tmp_path / "D"
    bar = root / "CraftBar"
    scripts = bar / ".venv" / "Scripts"
    scripts.mkdir(parents=True)
    home = tmp_path / "base python"
    home.mkdir()
    (home / "pythonw.exe").write_bytes(_pe(2, b"gui"))
    for dll in ("python3.dll", "python312.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        (home / dll).write_bytes(dll.encode())
    (bar / ".venv" / "pyvenv.cfg").write_text(f"home = {home}\nversion_info = 3.12.13\n", encoding="utf-8")
    (scripts / "python.exe").write_bytes(_pe(3, b"launcher"))
    (scripts / "pythonw.exe").write_bytes(_pe(3, b"launcher"))
    (bar / "pyproject.toml").write_bytes(CODE_FILES["pyproject.toml"])
    (bar / ".version").write_text("0.1.0", encoding="utf-8")
    uv, _ = _fake_uv(tmp_path)
    manifest = write_manifest(tmp_path, [code_component("http://127.0.0.1:9/unused.zip")])
    code, progress, _ = run_engine(root, manifest, "-Uv", str(uv))
    assert code == 0, progress
    assert (scripts / "pythonw.exe").read_bytes() == _pe(2, b"gui")
    assert (scripts / "python312.dll").read_bytes() == b"python312.dll"
    assert (scripts / "vcruntime140_1.dll").exists()
    assert (scripts / "python.exe").read_bytes() == _pe(3, b"launcher")   # the console one stays


# ---------------------------------------------------------------- ComfyUI Desktop mode

def _desktop_setup(tmp_path, version="v0.46.4", sam=b"sam model " * 500):
    """A fake ComfyUI Desktop install (accents and spaces), its settings folder and a served release."""
    from tests.test_desktop_ps import make_install, write_config
    shared = tmp_path / "Shared é" / "models"
    (shared / "checkpoints").mkdir(parents=True)
    inst = make_install(tmp_path / "Comfy é", version=version)
    (Path(inst["installPath"]) / "ComfyUI" / "custom_nodes").mkdir()
    cfg = tmp_path / "cfg"
    write_config(cfg, [inst], models_dirs=[shared], yaml_base=shared)
    files = {"craftbar-0.1.0.zip": make_zip(CODE_FILES), "comfy.7z": b"never downloaded", "sam.bin": sam}
    base, stop = serve(files)
    comps = [code_component(f"{base}/craftbar-0.1.0.zip"), comfy_component(f"{base}/comfy.7z", files["comfy.7z"]),
             model_component(f"{base}/sam.bin", sam)]
    manifest = write_manifest(tmp_path, comps)
    return {"inst": inst, "shared": shared, "cfg": cfg, "manifest": manifest, "stop": stop, "sam": sam,
            "nodes": Path(inst["installPath"]) / "ComfyUI" / "custom_nodes" / "craftbar_nodes"}


def _run_desktop(tmp_path, d):
    return run_engine(tmp_path / "D", d["manifest"], "-Skip", "env", "-ComfyMode", "desktop",
                      "-DesktopId", d["inst"]["id"], "-DesktopConfig", str(d["cfg"]))


def _sam_requests(d):
    return [p for _, p, _ in d["stop"].log if p.endswith("/sam.bin")]


def test_desktop_mode_skips_comfyui_and_links_the_nodes(tmp_path):
    d = _desktop_setup(tmp_path)
    try:
        code, progress, items = _run_desktop(tmp_path, d)
    finally:
        d["stop"]()
    assert code == 0, progress
    assert [(i[0], i[2]) for i in items] == [("craftbar", "done"), ("env", "skipped"), ("comfyui", "skipped"),
                                             ("desktop-config", "done"), ("sam", "done")]
    assert os.path.isjunction(d["nodes"])
    assert (d["nodes"] / "__init__.py").read_bytes() == CODE_FILES["comfy_nodes/craftbar_nodes/__init__.py"]
    config = (tmp_path / "D" / "CraftBar" / "config.toml").read_text(encoding="utf-8")
    assert 'mode = "desktop"' in config and f'install_id = "{d["inst"]["id"]}"' in config
    assert not (tmp_path / "D" / "ComfyUI").exists()


def test_desktop_models_found_are_not_downloaded(tmp_path):
    d = _desktop_setup(tmp_path)
    (d["shared"] / "checkpoints" / "sam.safetensors").write_bytes(d["sam"])
    try:
        code, progress, items = _run_desktop(tmp_path, d)
        requests = _sam_requests(d)
    finally:
        d["stop"]()
    assert code == 0, progress
    assert requests == []
    assert dict((i[0], i[2]) for i in items)["sam"] == "done"
    assert not (tmp_path / "D" / "models" / "checkpoints" / "sam.safetensors").exists()


def test_desktop_missing_models_go_to_desktops_model_folder(tmp_path):
    """Desktop's own server (when the user opens Desktop) only sees Desktop's model folders: models go there."""
    d = _desktop_setup(tmp_path)
    try:
        code, progress, _ = _run_desktop(tmp_path, d)
    finally:
        d["stop"]()
    assert code == 0, progress
    ours = d["shared"] / "checkpoints" / "sam.safetensors"
    assert ours.read_bytes() == d["sam"]
    assert not (tmp_path / "D" / "models").exists()
    listed = (tmp_path / "D" / "logs" / "desktop-files.txt").read_text(encoding="utf-8").splitlines()
    assert listed == [f"junction|{d['nodes']}", f"model|{ours}"]
    assert "extra_model_paths" not in (tmp_path / "D" / "CraftBar" / "config.toml").read_text(encoding="utf-8")


def test_desktop_without_shared_folder_uses_the_install_models(tmp_path):
    d = _desktop_setup(tmp_path)
    (d["cfg"] / "settings.json").write_text("{}", encoding="utf-8")
    for y in (d["cfg"] / "instance-model-paths").iterdir():
        y.unlink()
    try:
        code, progress, _ = _run_desktop(tmp_path, d)
    finally:
        d["stop"]()
    assert code == 0, progress
    target = Path(d["inst"]["installPath"]) / "ComfyUI" / "models" / "checkpoints" / "sam.safetensors"
    assert target.read_bytes() == d["sam"]


def test_desktop_homonym_goes_to_a_craftbar_subfolder(tmp_path):
    d = _desktop_setup(tmp_path)
    theirs = d["shared"] / "checkpoints" / "sam.safetensors"
    theirs.write_bytes(b"their own model")
    try:
        code, progress, _ = _run_desktop(tmp_path, d)
    finally:
        d["stop"]()
    assert code == 0, progress
    assert theirs.read_bytes() == b"their own model"
    assert (d["shared"] / "checkpoints" / "craftbar" / "sam.safetensors").read_bytes() == d["sam"]
    config = (tmp_path / "D" / "CraftBar" / "config.toml").read_text(encoding="utf-8")
    assert '"sam.safetensors" = "craftbar/sam.safetensors"' in config


def test_desktop_too_old_is_refused(tmp_path):
    d = _desktop_setup(tmp_path, version="v0.42.1")
    try:
        code, progress, _ = _run_desktop(tmp_path, d)
    finally:
        d["stop"]()
    assert code != 0 and progress["state"] == "error"
    assert "0.46.0" in progress["message"] and "0.42.1" in progress["message"]
    assert not d["nodes"].exists()


def test_desktop_rerun_changes_nothing(tmp_path):
    d = _desktop_setup(tmp_path)
    root = tmp_path / "D"
    try:
        code, progress, _ = _run_desktop(tmp_path, d)
        assert code == 0, progress
        first = [(root / "CraftBar" / "config.toml").read_text(encoding="utf-8"),
                 (root / "logs" / "desktop-files.txt").read_text(encoding="utf-8")]
        d["stop"].log.clear()
        code, progress, _ = _run_desktop(tmp_path, d)
        requests = _sam_requests(d)
    finally:
        d["stop"]()
    assert code == 0, progress
    assert requests == []
    assert [(root / "CraftBar" / "config.toml").read_text(encoding="utf-8"),
            (root / "logs" / "desktop-files.txt").read_text(encoding="utf-8")] == first
    assert first[0].count("[comfy]") == 1


def test_desktop_ignores_models_only_in_craftbars_own_folder(tmp_path):
    """A model left in <D>/models by an earlier separate install is invisible to Desktop's ComfyUI: it must
    still be put in Desktop's model folder."""
    d = _desktop_setup(tmp_path)
    old = tmp_path / "D" / "models" / "checkpoints" / "sam.safetensors"
    old.parent.mkdir(parents=True)
    old.write_bytes(d["sam"])
    try:
        code, progress, _ = _run_desktop(tmp_path, d)
    finally:
        d["stop"]()
    assert code == 0, progress
    assert (d["shared"] / "checkpoints" / "sam.safetensors").read_bytes() == d["sam"]
