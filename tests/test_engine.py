"""The PowerShell install engine (installer/engine.ps1), driven against a local HTTP server."""
import hashlib
import json
import os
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


def run_engine(root, manifest, *args):
    """Run the engine to completion -> (exit_code, progress: dict, items: list[(id, label, state)])."""
    proc = subprocess.run(_command(root, manifest, *args), env=_env(), capture_output=True,
                          text=True, timeout=60)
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
        assert code == 1, progress
        assert progress["state"] == "error"
        assert items[0][2] == "error"
        part = root / "models" / "big.bin.part"
        assert part.stat().st_size == 40_000
        code, progress, items = run_engine(root, manifest)
        log = list(stop.log)
    finally:
        stop()
    assert code == 0, progress
    assert (root / "models" / "big.bin").read_bytes() == data
    assert ("GET", "/big.bin", "bytes=40000-") in log
    assert items[0][2] == "done"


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
