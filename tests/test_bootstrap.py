"""installer/bootstrap.ps1: fetches the latest component list (data only), then runs the bundled engine."""
import json
import os
import shutil
import socket
import subprocess
from pathlib import Path

import pytest

from tests.engine_server import serve
from tests.test_engine import POWERSHELL, _env, read_progress

ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP = ROOT / "installer" / "bootstrap.ps1"

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell 5.1 only")

# Records how it was called (and which copy ran) in <Root>\engine-ran.json, then exits with $Code.
STUB_ENGINE = """\
param([string]$Root, [string]$Manifest, [string]$ProgressFile, [string]$Skip = "", [switch]$NoModels,
      [string]$SevenZip, [string]$Uv, [string]$CodeDir, [string]$Lang = "fr", [int]$OwnerPid = 0,
      [string]$ComfyMode = "portable", [string]$DesktopId = "", [string]$ModelsTo = "desktop",
      [string]$DesktopConfig = "")
$info = [ordered]@{ which = "%(which)s"; root = $Root; manifest = $Manifest; progress = $ProgressFile
                    skip = $Skip; nomodels = [bool]$NoModels; sevenzip = $SevenZip; uv = $Uv; lang = $Lang
                    script = $PSCommandPath; owner = $OwnerPid; comfy_mode = $ComfyMode; desktop_id = $DesktopId
                    models_to = $ModelsTo; desktop_config = $DesktopConfig }
[IO.File]::WriteAllText((Join-Path $Root "engine-ran.json"), ($info | ConvertTo-Json))
%(body)s
exit %(code)d
"""

WRITE_DONE = """\
$p = $ProgressFile; if (-not $p) { $p = Join-Path $Root "logs\\install-progress.txt" }
[IO.File]::WriteAllText($p, "state=done`r`n")
"""


def stub_engine(which, code=0, body=WRITE_DONE):
    return (STUB_ENGINE % {"which": which, "code": code, "body": body}).encode("utf-8")


def manifest_bytes(min_installer=1, version="0.2.0"):
    return json.dumps({"version": version, "min_installer": min_installer, "components": []}).encode()


@pytest.fixture
def setup_dir(tmp_path):
    """A copy of the wizard's {app}\\setup: bootstrap.ps1, a stub bundled engine, the two tools."""
    d = tmp_path / "setup"
    d.mkdir()
    shutil.copy(BOOTSTRAP, d / "bootstrap.ps1")
    shutil.copy(BOOTSTRAP.parent / "desktop.ps1", d / "desktop.ps1")
    (d / "engine.ps1").write_bytes(stub_engine("bundled"))
    (d / "7zr.exe").write_bytes(b"")
    (d / "uv.exe").write_bytes(b"")
    return d


def run_bootstrap(setup_dir, root, base, *args, timeout=60):
    env = _env()
    env["CRAFTBAR_RELEASE_BASE"] = base
    cmd = [str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
           str(setup_dir / "bootstrap.ps1"), "-Root", str(root), *[str(a) for a in args]]
    with subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                          errors="replace") as popen:
        try:
            stdout, stderr = popen.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            popen.kill()
            raise
    proc = subprocess.CompletedProcess(cmd, popen.returncode, stdout, stderr)
    proc.pid = popen.pid   # the bootstrap's own PID (the wizard watches it through pid=)
    ran = Path(root) / "engine-ran.json"
    info = json.loads(ran.read_text(encoding="utf-8-sig")) if ran.exists() else None
    return proc, info


def closed_port_url():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{port}"


def progress(root):
    return read_progress(Path(root) / "logs" / "install-progress.txt")[0]


def test_bootstrap_file_is_utf8_bom_with_crlf():
    raw = BOOTSTRAP.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert b"\n" not in raw.replace(b"\r\n", b"")


def test_bootstrap_runs_the_bundled_engine_with_the_latest_manifest(tmp_path, setup_dir):
    # an engine.ps1 is on the server too: it must never be downloaded (no download-and-execute)
    base, stop = serve({"components.json": manifest_bytes()})
    try:
        root = tmp_path / "D"
        proc, info = run_bootstrap(setup_dir, root, base, "-Lang", "en", "-Skip", "vitmatte", "-NoModels")
        log = [path for _, path, _ in stop.log]
    finally:
        stop()
    assert proc.returncode == 0, proc.stderr
    assert log == ["/components.json"]
    downloads = root / "downloads"
    assert not (downloads / "engine.ps1").exists()
    assert info["which"] == "bundled"
    assert Path(info["script"]) == setup_dir / "engine.ps1"
    assert Path(info["manifest"]) == downloads / "components.json"
    assert json.loads((downloads / "components.json").read_text())["version"] == "0.2.0"
    assert Path(info["root"]) == root
    assert (info["lang"], info["skip"], info["nomodels"]) == ("en", "vitmatte", True)
    # the bundled engine finds 7zr.exe and uv.exe next to itself
    assert (info["sevenzip"], info["uv"]) == ("", "")
    assert progress(root)["state"] == "done"


def test_bootstrap_returns_the_engine_exit_code(tmp_path, setup_dir):
    (setup_dir / "engine.ps1").write_bytes(stub_engine("bundled", code=3))
    base, stop = serve({"components.json": manifest_bytes()})
    try:
        proc, info = run_bootstrap(setup_dir, tmp_path / "D", base)
    finally:
        stop()
    assert proc.returncode == 3
    assert info["which"] == "bundled"
    assert (info["lang"], info["skip"], info["nomodels"]) == ("fr", "", False)


def test_bootstrap_passes_a_given_progress_file(tmp_path, setup_dir):
    base, stop = serve({"components.json": manifest_bytes()})
    try:
        custom = tmp_path / "p" / "prog.txt"
        proc, info = run_bootstrap(setup_dir, tmp_path / "D", base, "-ProgressFile", custom)
    finally:
        stop()
    assert proc.returncode == 0, proc.stderr
    assert Path(info["progress"]) == custom
    assert read_progress(custom)[0]["state"] == "done"


def test_bootstrap_refuses_a_too_old_installer(tmp_path, setup_dir):
    base, stop = serve({"components.json": manifest_bytes(min_installer=2)})
    try:
        root = tmp_path / "D"
        proc, info = run_bootstrap(setup_dir, root, base, "-Lang", "en")
    finally:
        stop()
    assert proc.returncode == 1
    assert info is None
    p = progress(root)
    assert p["state"] == "error"
    assert "releases/latest/download/CraftBar-Setup.exe" in p["message"]


def test_bootstrap_without_connection_nor_previous_manifest_reports_an_error(tmp_path, setup_dir):
    root = tmp_path / "D"
    proc, info = run_bootstrap(setup_dir, root, closed_port_url())
    assert proc.returncode == 1
    assert info is None
    p = progress(root)
    assert p["state"] == "error"
    assert "connexion" in p["message"]
    assert not (root / "downloads" / "components.json").exists()


def test_bootstrap_without_connection_reuses_the_previous_manifest(tmp_path, setup_dir):
    root = tmp_path / "D"
    (root / "downloads").mkdir(parents=True)
    previous = root / "downloads" / "components.json"
    previous.write_bytes(manifest_bytes(version="0.1.0"))
    proc, info = run_bootstrap(setup_dir, root, closed_port_url())
    assert proc.returncode == 0, proc.stderr
    assert info["which"] == "bundled"
    assert Path(info["script"]) == setup_dir / "engine.ps1"
    assert Path(info["manifest"]) == previous
    assert json.loads(previous.read_text())["version"] == "0.1.0"


def test_bootstrap_keeps_the_previous_manifest_when_the_release_is_missing(tmp_path, setup_dir):
    base, stop = serve({})   # reachable, but 404
    try:
        root = tmp_path / "D"
        (root / "downloads").mkdir(parents=True)
        previous = root / "downloads" / "components.json"
        previous.write_bytes(manifest_bytes(version="0.1.0"))
        proc, info = run_bootstrap(setup_dir, root, base)
    finally:
        stop()
    assert proc.returncode == 1
    assert info is None
    assert progress(root)["state"] == "error"
    assert json.loads(previous.read_text())["version"] == "0.1.0"


def test_bootstrap_reports_an_engine_that_stopped_without_a_final_state(tmp_path, setup_dir):
    (setup_dir / "engine.ps1").write_bytes(stub_engine("bundled", code=7, body=""))
    base, stop = serve({"components.json": manifest_bytes()})
    try:
        root = tmp_path / "D"
        proc, info = run_bootstrap(setup_dir, root, base)
    finally:
        stop()
    assert info["which"] == "bundled"
    assert proc.returncode == 1
    p = progress(root)
    assert p["state"] == "error"
    assert "7" in p["message"]


def test_bootstrap_honours_a_cancel_request_made_before_the_engine_starts(tmp_path, setup_dir):
    base, stop = serve({"components.json": manifest_bytes()})
    try:
        root = tmp_path / "D"
        (root / "logs").mkdir(parents=True)
        cancel = root / "logs" / "install-progress.txt.cancel"
        cancel.write_bytes(b"")
        proc, info = run_bootstrap(setup_dir, root, base)
    finally:
        stop()
    assert proc.returncode == 2
    assert info is None
    assert progress(root)["state"] == "cancelled"
    assert not cancel.exists()


def created(setup_dir):
    path = setup_dir / "created.txt"
    return path.read_text(encoding="utf-8").split() if path.exists() else []


def test_bootstrap_records_only_the_folders_it_created(tmp_path, setup_dir):
    # the uninstaller deletes only what created.txt lists: a folder that was there before must not be in it
    root = tmp_path / "D"
    (root / "ComfyUI").mkdir(parents=True)
    (root / "ComfyUI" / "mine.txt").write_text("user data")
    (root / "outputs").mkdir()
    body = WRITE_DONE + '[void][IO.Directory]::CreateDirectory((Join-Path $Root "CraftBar"))\n'
    (setup_dir / "engine.ps1").write_bytes(stub_engine("bundled", body=body))
    base, stop = serve({"components.json": manifest_bytes()})
    try:
        proc, _ = run_bootstrap(setup_dir, root, base)
        assert proc.returncode == 0, proc.stderr
        assert sorted(created(setup_dir)) == ["CraftBar", "downloads", "logs"]
        # a later run (update) adds nothing twice and still not the user's folders
        (root / "models").mkdir()
        proc, _ = run_bootstrap(setup_dir, root, base)
    finally:
        stop()
    assert proc.returncode == 0, proc.stderr
    assert sorted(created(setup_dir)) == ["CraftBar", "downloads", "logs"]


def test_bootstrap_records_its_folders_even_when_it_fails(tmp_path, setup_dir):
    root = tmp_path / "D"
    proc, _ = run_bootstrap(setup_dir, root, closed_port_url())
    assert proc.returncode == 1
    assert sorted(created(setup_dir)) == ["downloads", "logs"]


def test_bootstrap_writes_its_pid_for_the_wizard_and_passes_it_to_the_engine(tmp_path, setup_dir):
    # the wizard watches this PID: if the process is gone before a final state, it reports a stopped install
    root = tmp_path / "D"
    proc, info = run_bootstrap(setup_dir, root, closed_port_url())
    assert proc.returncode == 1
    p = progress(root)
    assert p["state"] == "error"
    assert int(p["pid"]) == proc.pid

    base, stop = serve({"components.json": manifest_bytes()})
    try:
        proc, info = run_bootstrap(setup_dir, tmp_path / "E", base)
    finally:
        stop()
    assert proc.returncode == 0, proc.stderr
    assert info["owner"] == proc.pid       # the engine keeps writing the bootstrap's PID


def _desktop_config(tmp_path, n=2):
    from tests.test_desktop_ps import make_install, write_config
    shared = tmp_path / "Shared é" / "models"
    shared.mkdir(parents=True)
    installs = [make_install(tmp_path / "installs", f"ComfyUI{k}") for k in range(n)]
    write_config(tmp_path / "cfg", installs, models_dirs=[shared], yaml_base=shared)
    return tmp_path / "cfg", installs, shared


def _detect(tmp_path, setup_dir, cfg):
    out = tmp_path / "desktop.txt"
    proc = subprocess.run([str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                           str(setup_dir / "bootstrap.ps1"), "-Detect", str(out), "-DesktopConfig", str(cfg)],
                          env=_env(), capture_output=True, text=True, errors="replace", timeout=60)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return out.read_text(encoding="utf-8").splitlines()


def test_detect_mode_writes_installs(tmp_path, setup_dir):
    cfg, installs, shared = _desktop_config(tmp_path)
    lines = _detect(tmp_path, setup_dir, cfg)
    assert lines[0] == "count=2"
    assert [l for l in lines if l.startswith("install=")] == [
        f"install={i['id']}|{i['name']}|{i['installPath']}|0.46.4|1" for i in installs]
    assert f"models={shared}" in lines


def test_detect_mode_without_desktop(tmp_path, setup_dir):
    assert _detect(tmp_path, setup_dir, tmp_path / "none") == ["count=0"]


def test_desktop_arguments_reach_the_engine(tmp_path, setup_dir):
    base, stop = serve({"components.json": manifest_bytes()})
    try:
        proc, info = run_bootstrap(setup_dir, tmp_path / "D", base, "-ComfyMode", "desktop", "-DesktopId", "inst-1",
                                   "-ModelsTo", "craftbar", "-DesktopConfig", str(tmp_path / "cfg"))
    finally:
        stop()
    assert proc.returncode == 0, proc.stderr
    assert (info["comfy_mode"], info["desktop_id"], info["models_to"]) == ("desktop", "inst-1", "craftbar")
    assert Path(info["desktop_config"]) == tmp_path / "cfg"
