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
