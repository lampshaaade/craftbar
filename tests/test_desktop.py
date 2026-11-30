"""craftbar/desktop.py: the bar reads ComfyUI Desktop's settings and starts its ComfyUI hidden."""
import json
from pathlib import Path

from craftbar import desktop
from tests.test_desktop_ps import make_install, write_config


def _setup(tmp_path, version="v0.46.4"):
    inst = make_install(tmp_path / "Comfy é", version=version)
    cfg = tmp_path / "cfg"
    write_config(cfg, [inst], models_dirs=[tmp_path / "shared"], yaml_base=tmp_path / "shared")
    settings = json.loads((cfg / "settings.json").read_text(encoding="utf-8"))
    settings.update({"inputDir": str(tmp_path / "in"), "outputDir": str(tmp_path / "out é")})
    (cfg / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    return inst, cfg


def test_load_install_reads_path_version_and_python(tmp_path):
    inst, cfg = _setup(tmp_path)
    d = desktop.load_install(inst["id"], cfg)
    assert d == desktop.DesktopInstall(id=inst["id"], name="ComfyUI", install_path=Path(inst["installPath"]),
                                       version="0.46.4",
                                       python=Path(inst["installPath"]) / "ComfyUI" / ".venv" / "Scripts" / "python.exe")


def test_load_install_unknown_or_broken_returns_none(tmp_path):
    inst, cfg = _setup(tmp_path)
    assert desktop.load_install("inst-other", cfg) is None
    assert desktop.load_install(inst["id"], tmp_path / "nowhere") is None
    (cfg / "installations.json").write_text("{broken", encoding="utf-8")
    assert desktop.load_install(inst["id"], cfg) is None


def test_server_command_matches_desktop(tmp_path):
    inst, cfg = _setup(tmp_path)
    d = desktop.load_install(inst["id"], cfg)
    yaml = cfg / "instance-model-paths" / f"{inst['id']}.yaml"
    cmd, cwd = desktop.server_command(d, 8188, config_dir=cfg)
    assert cwd == d.install_path
    assert cmd == [str(d.python), "-s", r"ComfyUI\main.py", "--extra-model-paths-config", str(yaml),
                   "--input-directory", str(tmp_path / "in"), "--output-directory", str(tmp_path / "out é"),
                   "--port", "8188"]
    ours = tmp_path / "extra_model_paths.yaml"
    cmd, _ = desktop.server_command(d, 8188, extra_yaml=ours, config_dir=cfg)
    assert cmd[3:7] == ["--extra-model-paths-config", str(yaml), "--extra-model-paths-config", str(ours)]
    assert "--enable-manager" not in cmd


def test_running_server_port_reads_the_port_of_that_install_only(tmp_path):
    inst, cfg = _setup(tmp_path)
    d = desktop.load_install(inst["id"], cfg)
    py = str(d.python).upper()   # Windows paths: case does not matter
    other = (11, r"E:\other\ComfyUI\.venv\Scripts\python.exe -s ComfyUI\main.py --port 8000")
    assert desktop.running_server_port(d, [other, (12, f"{py} -s ComfyUI\\main.py --enable-manager --port 8189")]) == 8189
    assert desktop.running_server_port(d, [other, (12, f"{py} -s ComfyUI\\main.py")]) == 8188
    assert desktop.running_server_port(d, [other, (13, f"{py} -s ComfyUI\\main.py --help")]) is None
    assert desktop.running_server_port(d, [other]) is None


def test_version_ok():
    assert desktop.version_ok("0.46.4") and desktop.version_ok("0.46.0") and desktop.version_ok("1.0")
    assert not desktop.version_ok("0.42.1")
    assert desktop.version_ok("")   # unknown: the bar checks the server itself


def test_running_server_port_skips_our_own_hidden_server(tmp_path):
    """The .venv launcher runs a child with the same command line: both are ours when we started the launcher."""
    inst, cfg = _setup(tmp_path)
    d = desktop.load_install(inst["id"], cfg)
    main = "ComfyUI" + chr(92) + "main.py"
    line = f"{d.python} -s {main} --port 8188"
    ours = [(100, line, 1), (101, line, 100)]
    assert desktop.running_server_port(d, ours, exclude={100}) is None
    assert desktop.running_server_port(d, ours + [(200, f"{d.python} -s {main} --port 8189", 50)],
                                       exclude={100}) == 8189
