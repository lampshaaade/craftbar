from pathlib import Path

from craftbar.config import load


def test_defaults_sit_next_to_the_bar_folder(tmp_path):
    repo = tmp_path / "AI" / "CraftBar"
    repo.mkdir(parents=True)
    p = load(env={}, repo=repo)
    root = tmp_path / "AI"
    assert p.root == root
    assert p.comfy == root / "ComfyUI" and p.models == root / "models"
    assert p.photocraft == root / "PhotoCraft" and p.bridge == root / "photocraft-bridge"
    assert p.outputs == root / "outputs" and p.logs == root / "logs"


def test_root_from_the_environment(tmp_path):
    p = load(env={"CRAFTBAR_ROOT": str(tmp_path / "X")}, repo=tmp_path / "repo")
    assert p.comfy == tmp_path / "X" / "ComfyUI"


def test_config_file_sets_root_and_single_paths(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "config.toml").write_text(
        f'root = "{(tmp_path / "AI").as_posix()}"\n[paths]\ncomfy = "{(tmp_path / "Comfy").as_posix()}"\n',
        encoding="utf-8")
    p = load(env={}, repo=repo)
    assert p.root == tmp_path / "AI"
    assert p.comfy == tmp_path / "Comfy"                 # set explicitly
    assert p.models == tmp_path / "AI" / "models"        # still from the root


def test_environment_wins_over_the_file(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "config.toml").write_text('root = "C:/elsewhere"\n', encoding="utf-8")
    p = load(env={"CRAFTBAR_ROOT": str(tmp_path)}, repo=repo)
    assert p.root == Path(tmp_path)


def test_comfy_settings_default_portable(tmp_path):
    from craftbar.config import ComfySettings, load_comfy
    assert load_comfy(tmp_path) == ComfySettings()
    assert load_comfy(tmp_path).mode == "portable"


def test_comfy_settings_desktop_block(tmp_path):
    from craftbar.config import load_comfy
    (tmp_path / "config.toml").write_text(
        'root = "D:/AI"\n'
        '# --- installer: comfy ---\n[comfy]\nmode = "desktop"\ninstall_id = "inst-1"\n'
        'extra_model_paths = "D:/AI/CraftBar/extra_model_paths.yaml"\n[models]\n'
        '"birefnet_hr_matting.safetensors" = "craftbar/birefnet_hr_matting.safetensors"\n'
        '# --- end installer: comfy ---\n', encoding="utf-8")
    c = load_comfy(tmp_path)
    assert (c.mode, c.install_id) == ("desktop", "inst-1")
    assert c.extra_model_paths == Path("D:/AI/CraftBar/extra_model_paths.yaml")
    assert c.model_names == {"birefnet_hr_matting.safetensors": "craftbar/birefnet_hr_matting.safetensors"}
