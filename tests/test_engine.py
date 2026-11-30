"""The PowerShell install engine (installer/engine.ps1), driven against a local HTTP server."""
import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from tests.engine_server import serve

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "installer" / "engine.ps1"
POWERSHELL = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell 5.1 only")


def _env():
    env = dict(os.environ)
    # A PowerShell 7 parent may leave PS7 module folders in PSModulePath, which 5.1 cannot load.
    system = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    env["PSModulePath"] = ";".join([
        str(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "WindowsPowerShell" / "Modules"),
        str(system / "System32" / "WindowsPowerShell" / "v1.0" / "Modules"),
    ])
    env["CRAFTBAR_RETRY_DELAYS"] = "0,0,0"   # keep the automatic retries, without the back-off
    return env


def _command(root, manifest, *args):
    return [str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ENGINE),
            "-Root", str(root), "-Manifest", str(manifest), *[str(a) for a in args]]


def progress_path(root) -> Path:
    return Path(root) / "logs" / "install-progress.txt"


def read_progress(path):
    progress, items = {}, []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if not sep:
            continue
        if key == "item":
            items.append(tuple(value.split("|")))
        else:
            progress[key] = value
    return progress, items


def run_engine(root, manifest, *args, timeout=60):
    """Run the engine to completion -> (exit_code, progress: dict, items: list[(id, label, state)])."""
    proc = subprocess.run(_command(root, manifest, *args), env=_env(), capture_output=True,
                          text=True, errors="replace", timeout=timeout)
    path = progress_path(root)
    if not path.exists():
        raise AssertionError(f"no progress file; stdout={proc.stdout!r} stderr={proc.stderr!r}")
    progress, items = read_progress(path)
    return proc.returncode, progress, items


def payload(n, seed=0):
    return bytes((i * 7 + seed) % 251 for i in range(n))


def file_component(cid, url, data, dest, sha=None):
    return {"id": cid, "label": f"Fichier {cid}", "kind": "file", "url": url, "size": len(data),
            "sha256": sha if sha is not None else hashlib.sha256(data).hexdigest(), "dest": dest}


def write_manifest(tmp_path, components):
    path = tmp_path / "components.json"
    path.write_text(json.dumps({"version": "0.1.0", "min_installer": 1, "components": components}),
                    encoding="utf-8")
    return path


def test_engine_file_is_utf8_bom_with_crlf():
    raw = ENGINE.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert b"\n" not in raw.replace(b"\r\n", b"")


def test_downloads_and_verifies(tmp_path):
    big, small = payload(100_000), payload(1_000, seed=3)
    base, stop = serve({"big.bin": big, "small.bin": small})
    try:
        root = tmp_path / "D"
        manifest = write_manifest(tmp_path, [
            file_component("big", f"{base}/big.bin", big, r"models\a\big.bin"),
            file_component("small", f"{base}/small.bin", small, r"models\b\small.bin"),
        ])
        code, progress, items = run_engine(root, manifest)
    finally:
        stop()
    assert code == 0, progress
    assert (root / "models" / "a" / "big.bin").read_bytes() == big
    assert (root / "models" / "b" / "small.bin").read_bytes() == small
    assert progress["state"] == "done"
    assert progress["version"] == "0.1.0"
    assert int(progress["all_done"]) == int(progress["all_total"]) == 101_000
    assert [(i[0], i[2]) for i in items] == [("big", "done"), ("small", "done")]
    assert not list(root.rglob("*.part"))
    assert (root / "logs" / "install.log").exists()


def test_resumes_after_a_dropped_connection(tmp_path):
    data = payload(100_000)
    base, stop = serve({"big.bin": data}, drop_after=40_000)
    try:
        root = tmp_path / "D"
        manifest = write_manifest(tmp_path, [file_component("big", f"{base}/big.bin", data, r"models\big.bin")])
        code, progress, items = run_engine(root, manifest)
        log = list(stop.log)
    finally:
        stop()
    assert code == 0, progress
    assert (root / "models" / "big.bin").read_bytes() == data
    assert log == [("GET", "/big.bin", None), ("GET", "/big.bin", "bytes=40000-")]
    assert items[0][2] == "done"


def test_gives_up_after_the_retries_and_keeps_the_part(tmp_path):
    data = payload(100_000)
    base, stop = serve({"big.bin": data}, drop_after=10_000, drop_always=True)
    try:
        root = tmp_path / "D"
        manifest = write_manifest(tmp_path, [file_component("big", f"{base}/big.bin", data, r"models\big.bin")])
        code, progress, items = run_engine(root, manifest)
        log = list(stop.log)
    finally:
        stop()
    assert code == 1, progress
    assert progress["state"] == "error"
    assert items[0][2] == "error"
    # first try + 3 retries, each one resuming from the .part
    assert [r[2] for r in log] == [None, "bytes=10000-", "bytes=20000-", "bytes=30000-"]
    assert (root / "models" / "big.bin.part").stat().st_size == 40_000
    assert not (root / "models" / "big.bin").exists()


def test_server_error_is_retried(tmp_path):
    data = payload(3_000)
    base, stop = serve({"a.bin": data}, fail=503, fail_times=1)
    try:
        root = tmp_path / "D"
        manifest = write_manifest(tmp_path, [file_component("a", f"{base}/a.bin", data, r"models\a.bin")])
        code, progress, _ = run_engine(root, manifest)
        log = list(stop.log)
    finally:
        stop()
    assert code == 0, progress
    assert len(log) == 2
    assert (root / "models" / "a.bin").read_bytes() == data


@pytest.mark.parametrize("lang, words", [(None, ["échec", "a.bin", "404"]), ("en", ["failed", "a.bin", "404"])])
def test_http_error_gives_a_clear_message(tmp_path, lang, words):
    data = payload(3_000)
    base, stop = serve({"a.bin": data}, fail=404)
    try:
        root = tmp_path / "D"
        manifest = write_manifest(tmp_path, [file_component("a", f"{base}/a.bin", data, r"models\a.bin")])
        args = ["-Lang", lang] if lang else []
        code, progress, items = run_engine(root, manifest, *args)
        log = list(stop.log)
    finally:
        stop()
    assert code == 1
    assert progress["state"] == "error"
    for word in words:
        assert word in progress["message"].lower()
    assert len(log) == 1   # a 4xx is not retried
    assert items[0][2] == "error"


def test_server_ignoring_range_restarts_cleanly(tmp_path):
    data = payload(50_000)
    base, stop = serve({"a.bin": data}, ignore_range=True)
    try:
        root = tmp_path / "D"
        (root / "models").mkdir(parents=True)
        (root / "models" / "a.bin.part").write_bytes(data[:20_000])
        manifest = write_manifest(tmp_path, [file_component("a", f"{base}/a.bin", data, r"models\a.bin")])
        code, progress, _ = run_engine(root, manifest)
        log = list(stop.log)
    finally:
        stop()
    assert code == 0, progress
    assert log == [("GET", "/a.bin", "bytes=20000-")]
    assert (root / "models" / "a.bin").read_bytes() == data


def test_oversized_part_is_deleted_and_restarted(tmp_path):
    data = payload(10_000)
    base, stop = serve({"a.bin": data})
    try:
        root = tmp_path / "D"
        (root / "models").mkdir(parents=True)
        (root / "models" / "a.bin.part").write_bytes(payload(15_000, seed=9))
        manifest = write_manifest(tmp_path, [file_component("a", f"{base}/a.bin", data, r"models\a.bin")])
        code, progress, _ = run_engine(root, manifest)
        log = list(stop.log)
    finally:
        stop()
    assert code == 0, progress
    assert log == [("GET", "/a.bin", None)]
    assert (root / "models" / "a.bin").read_bytes() == data


def _unknown_size(component):
    component["size"] = 0
    component["sha256"] = ""
    return component


def test_416_restarts_the_download(tmp_path):
    # Unknown size (like the code zip): a stale .part as long as the file gets a 416.
    data = payload(10_000)
    base, stop = serve({"a.bin": data})
    try:
        root = tmp_path / "D"
        (root / "models").mkdir(parents=True)
        (root / "models" / "a.bin.part").write_bytes(payload(10_000, seed=5))
        manifest = write_manifest(tmp_path, [_unknown_size(
            file_component("a", f"{base}/a.bin", data, r"models\a.bin"))])
        code, progress, _ = run_engine(root, manifest)
        log = list(stop.log)
    finally:
        stop()
    assert code == 0, progress
    assert log == [("GET", "/a.bin", "bytes=10000-"), ("GET", "/a.bin", None)]
    assert (root / "models" / "a.bin").read_bytes() == data


def test_unknown_size_download_is_checked_against_content_length(tmp_path):
    data = payload(50_000)
    base, stop = serve({"a.bin": data}, drop_after=10_000, drop_always=True)
    try:
        root = tmp_path / "D"
        manifest = write_manifest(tmp_path, [_unknown_size(
            file_component("a", f"{base}/a.bin", data, r"models\a.bin"))])
        code, progress, _ = run_engine(root, manifest)
    finally:
        stop()
    assert code == 1, progress
    assert not (root / "models" / "a.bin").exists()
    assert (root / "models" / "a.bin.part").stat().st_size == 40_000


def test_unknown_size_download_resumes(tmp_path):
    data = payload(50_000)
    base, stop = serve({"a.bin": data}, drop_after=10_000)
    try:
        root = tmp_path / "D"
        manifest = write_manifest(tmp_path, [_unknown_size(
            file_component("a", f"{base}/a.bin", data, r"models\a.bin"))])
        code, progress, _ = run_engine(root, manifest)
        log = list(stop.log)
    finally:
        stop()
    assert code == 0, progress
    assert log == [("GET", "/a.bin", None), ("GET", "/a.bin", "bytes=10000-")]
    assert (root / "models" / "a.bin").read_bytes() == data


def test_cancel_during_checksum(tmp_path):
    size = 400 * 1024 * 1024
    root = tmp_path / "D"
    (root / "models").mkdir(parents=True)
    part = root / "models" / "zero.bin.part"
    with open(part, "wb") as f:
        f.truncate(size)   # already complete: no download, straight to the SHA-256
    h = hashlib.sha256()
    block = bytes(1 << 20)
    for _ in range(size >> 20):
        h.update(block)
    comp = {"id": "zero", "label": "Zéro", "kind": "file", "url": "http://127.0.0.1:1/zero.bin",
            "size": size, "sha256": h.hexdigest(), "dest": r"models\zero.bin"}
    manifest = write_manifest(tmp_path, [comp])
    path = progress_path(root)
    proc = subprocess.Popen(_command(root, manifest), env=_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    deadline = time.monotonic() + 20
    seen = False
    while time.monotonic() < deadline and proc.poll() is None:
        try:
            progress, _ = read_progress(path)
            if progress.get("step") == "zero" and progress.get("file") == "Vérification…":
                seen = True
                break
        except (OSError, ValueError):
            pass
        time.sleep(0.01)
    Path(str(path) + ".cancel").write_text("", encoding="utf-8")
    code = proc.wait(timeout=30)
    progress, _ = read_progress(path)
    assert seen
    assert code == 2, progress
    assert progress["state"] == "cancelled"
    assert part.exists()
    assert not (root / "models" / "zero.bin").exists()


def test_unwritable_progress_file_is_logged(tmp_path):
    root = tmp_path / "D"
    manifest = write_manifest(tmp_path, [])
    code, _, _ = run_engine(root, manifest)
    assert code == 0
    with open(progress_path(root), "r+b"):   # no FILE_SHARE_DELETE: the engine cannot replace it
        proc = subprocess.run(_command(root, manifest), env=_env(), capture_output=True, text=True,
                              timeout=60)
    assert proc.returncode == 0
    log = (root / "logs" / "install.log").read_text(encoding="utf-8")
    assert "progress file" in log.lower()


@pytest.mark.parametrize("lang, prefix", [(None, "Erreur pendant « Fichier x » : "),
                                          ("en", "Error while installing “Fichier x”: ")])
def test_unexpected_error_names_the_component(tmp_path, lang, prefix):
    data = payload(1_000)
    base, stop = serve({"x.bin": data})
    try:
        root = tmp_path / "D"
        (root / "models" / "x.bin").mkdir(parents=True)   # a folder where the file should go
        (root / "models" / "x.bin" / "keep.txt").write_text("keep", encoding="utf-8")
        manifest = write_manifest(tmp_path, [file_component("x", f"{base}/x.bin", data, r"models\x.bin")])
        args = ["-Lang", lang] if lang else []
        code, progress, _ = run_engine(root, manifest, *args)
    finally:
        stop()
    assert code == 1
    assert progress["message"].startswith(prefix), progress["message"]
    assert len(progress["message"]) > len(prefix)
    assert (root / "models" / "x.bin" / "keep.txt").exists()


def test_bad_checksum_is_reported_and_removed(tmp_path):
    data = payload(5_000)
    base, stop = serve({"bad.bin": data})
    try:
        root = tmp_path / "D"
        manifest = write_manifest(tmp_path, [
            file_component("bad", f"{base}/bad.bin", data, r"models\bad.bin", sha="0" * 64)])
        code, progress, items = run_engine(root, manifest)
    finally:
        stop()
    assert code == 1
    assert progress["state"] == "error"
    assert "bad.bin" in progress["message"]
    assert not (root / "models" / "bad.bin").exists()
    assert not (root / "models" / "bad.bin.part").exists()


def test_existing_file_with_right_size_is_skipped(tmp_path):
    data = payload(2_000)
    base, stop = serve({"here.bin": data})
    try:
        root = tmp_path / "D"
        (root / "models").mkdir(parents=True)
        (root / "models" / "here.bin").write_bytes(data)
        manifest = write_manifest(tmp_path, [file_component("here", f"{base}/here.bin", data, r"models\here.bin")])
        code, progress, items = run_engine(root, manifest)
        log = list(stop.log)
    finally:
        stop()
    assert code == 0, progress
    assert items == [("here", "Fichier here", "done")]
    assert log == []


def test_cancel_request_stops_cleanly(tmp_path):
    data = payload(200_000)
    base, stop = serve({"slow.bin": data}, delay=0.05)
    try:
        root = tmp_path / "D"
        manifest = write_manifest(tmp_path, [file_component("slow", f"{base}/slow.bin", data, r"models\slow.bin")])
        path = progress_path(root)
        proc = subprocess.Popen(_command(root, manifest), env=_env(), stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                progress, _ = read_progress(path)
                if int(progress.get("file_done") or 0) > 0:
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.02)
        Path(str(path) + ".cancel").write_text("", encoding="utf-8")
        code = proc.wait(timeout=30)
    finally:
        stop()
    progress, items = read_progress(path)
    assert code == 2, progress
    assert progress["state"] == "cancelled"
    assert items[0][2] != "done"
    part = root / "models" / "slow.bin.part"
    assert part.exists() and 0 < part.stat().st_size < len(data)
    assert not (root / "models" / "slow.bin").exists()


@pytest.mark.parametrize("lang, word", [(None, "connexion"), ("en", "connection")])
def test_unreachable_manifest_gives_a_clear_message(tmp_path, lang, word):
    args = ["-Lang", lang] if lang else []
    code, progress, _ = run_engine(tmp_path / "D", "http://127.0.0.1:1/components.json", *args)
    assert code == 1
    assert progress["state"] == "error"
    assert word in progress["message"].lower()


def test_skip_accepts_groups_and_ids(tmp_path):
    data = payload(1_000)
    base, stop = serve({"a.bin": data, "b.bin": data})
    try:
        root = tmp_path / "D"
        b = file_component("b", f"{base}/b.bin", data, r"models\b.bin")
        b["optional"] = "extra"
        manifest = write_manifest(tmp_path, [
            file_component("a", f"{base}/a.bin", data, r"models\a.bin"),
            b,
        ])
        code, progress, items = run_engine(root, manifest, "-Skip", "extra,a")
    finally:
        stop()
    assert code == 0, progress
    assert {i[0]: i[2] for i in items} == {"a": "skipped", "b": "skipped"}
    assert int(progress["all_total"]) == 0
    assert not (root / "models" / "a.bin").exists()
    assert stop.log == []


# ---------------------------------------------------------------- install.ps1 (console front-end)
INSTALL = ROOT / "install.ps1"


def run_install(tmp_path, manifest, *args, timeout=120):
    """install.ps1 against a fake manifest, a fake repository and a scratch root; never touches the desktop."""
    repo = tmp_path / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    (repo / "pyproject.toml").write_text("[project]\nname = 'x'\nversion = '0'\ndependencies = []\n",
                                         encoding="utf-8")
    cmd = [str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(INSTALL),
           "-Root", str(tmp_path / "D"), "-Repo", str(repo), "-Manifest", str(manifest),
           "-SkipModels", "-NoShortcut", "-Yes", *[str(a) for a in args]]
    # A stand-in nvidia-smi: install.ps1 checks for an NVIDIA GPU, which CI runners do not have.
    fake_bin = tmp_path / "fake_bin"
    fake_bin.mkdir(exist_ok=True)
    (fake_bin / "nvidia-smi.cmd").write_text("@echo Test GPU, 24576\n", encoding="ascii")
    env = _env()
    env["PATH"] = str(fake_bin) + os.pathsep + env.get("PATH", "")
    return subprocess.run(cmd, env=env, capture_output=True, text=True, errors="replace", timeout=timeout)


def test_install_ps1_is_utf8_bom_with_crlf():
    raw = INSTALL.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert b"\n" not in raw.replace(b"\r\n", b"")


def test_install_ps1_uses_the_engine(tmp_path):
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("photocraft.exe", b"exe")
    zdata = buf.getvalue()
    data = payload(5_000)
    base, stop = serve({"pc.zip": zdata, "m.bin": data})
    try:
        manifest = write_manifest(tmp_path, [
            {"id": "photocraft", "label": "PhotoCraft test", "kind": "zip", "url": f"{base}/pc.zip",
             "size": len(zdata), "sha256": hashlib.sha256(zdata).hexdigest(), "dest": "PhotoCraft",
             "marker": "photocraft.exe", "app": "photocraft"},
            file_component("model", f"{base}/m.bin", data, r"models\m.bin"),
        ])
        proc = run_install(tmp_path, manifest)
    finally:
        stop()
    out = proc.stdout
    assert proc.returncode == 0, out + proc.stderr
    assert "PhotoCraft test OK" in out
    assert "Fichier model OK" not in out and "Fichier model" in out   # -SkipModels: reported as skipped
    assert (tmp_path / "D" / "PhotoCraft" / "photocraft.exe").exists()
    assert not (tmp_path / "D" / "models" / "m.bin").exists()


def test_install_ps1_writes_the_missing_photocraft_version(tmp_path):
    """An install made by the old install.ps1 has no .version: it must not be extracted again."""
    pc = tmp_path / "D" / "PhotoCraft"
    pc.mkdir(parents=True)
    (pc / "photocraft.exe").write_bytes(b"old")
    manifest = write_manifest(tmp_path, [
        {"id": "photocraft", "label": "PhotoCraft test", "kind": "zip", "url": "http://127.0.0.1:1/x.zip",
         "size": 10, "sha256": "0" * 64, "dest": "PhotoCraft", "marker": "photocraft.exe", "app": "photocraft"},
    ])
    proc = run_install(tmp_path, manifest)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (pc / ".version").read_text(encoding="utf-8").strip() == "PhotoCraft test"
    assert (pc / "photocraft.exe").read_bytes() == b"old"


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv not on PATH")
def test_install_ps1_runs_the_env_step_through_the_engine(tmp_path):
    """The venv goes into the repository, uv's cache and Python under the root (nothing on C:)."""
    manifest = write_manifest(tmp_path, [
        {"id": "craftbar", "label": "CraftBar", "kind": "code", "url": "http://127.0.0.1:1/x.zip",
         "size": 0, "sha256": "", "dest": "CraftBar"},
    ])
    proc = run_install(tmp_path, manifest, timeout=300)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "CraftBar (skipped)" in proc.stdout
    assert "Python environment OK" in proc.stdout
    assert (tmp_path / "repo" / ".venv" / "Scripts" / "python.exe").exists()
    assert (tmp_path / "D" / ".uv" / "cache").is_dir()
    assert not (tmp_path / "D" / "CraftBar").exists()


def test_engine_writes_the_owner_pid_in_the_progress_file(tmp_path):
    manifest = write_manifest(tmp_path, [])
    code, progress, _ = run_engine(tmp_path / "D", manifest, "-OwnerPid", "4242")
    assert code == 0, progress
    assert progress["pid"] == "4242"
    code, progress, _ = run_engine(tmp_path / "E", manifest)
    assert "pid" not in progress
