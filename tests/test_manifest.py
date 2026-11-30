"""The release manifest: template contents and the code-archive filling."""
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

import craftbar

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "installer" / "components.json"
sys.path.insert(0, str(ROOT / "installer"))

IDS = {"craftbar", "comfyui", "photocraft", "qwen-diffusion", "qwen-text", "qwen-vae", "birefnet-hr",
       "sam", "lama", "vitmatte-config", "vitmatte-preprocessor", "vitmatte-model"}

HF = "https://huggingface.co"
# id -> (url, size, sha256); copied from the install.ps1 of the time (pinned model list)
MODELS = {
    "qwen-diffusion": (f"{HF}/Comfy-Org/Qwen-Image-2.1/resolve/main/diffusion_models/qwen_image_2.1_turbo_int8_convrot.safetensors",
                       7256787829, "8144a0182964aa8403ad6dbc011db837304167d235161b9aabaa8532e967314c"),
    "qwen-text": (f"{HF}/Comfy-Org/Qwen-Image-2.1/resolve/main/text_encoders/qwen3vl_8b_int8_convrot.safetensors",
                  9350798360, "8bfd0f6e12abf2d2d697ecc888e5e90b0d6741d6708f05799f53afa560452e8f"),
    "qwen-vae": (f"{HF}/Comfy-Org/Qwen-Image-2.1/resolve/main/vae/qwen_image_2.1_vae_bf16.safetensors",
                 675509688, "bb21f7473051e1ac368515dd3f2e15cd44d7a11748ee8823e1ddca3e4876b7c9"),
    "birefnet-hr": (f"{HF}/ZhengPeng7/BiRefNet_HR-matting/resolve/main/model.safetensors",
                    444473596, "a5a4de698739ea5e0e8bbab28e1b293dde95092b87a442d566cbc585c53cef55"),
    "sam": (f"{HF}/Comfy-Org/sam3.1/resolve/main/checkpoints/sam3.1_multiplex_fp16.safetensors",
            1745546848, "9ba99c92703c2e8b4f47de2d34a539bb8e18923049e238b780d70dbe6368eb03"),
    "lama": ("https://github.com/Sanster/models/releases/download/add_big_lama/big-lama.pt",
             205669692, "344c77bbcb158f17dd143070d1e789f38a66c04202311ae3a258ef66667a9ea9"),
    "vitmatte-config": (f"{HF}/hustvl/vitmatte-base-composition-1k/resolve/main/config.json",
                        783, "67d70e8cbd850adfde5714af6e1b4078cd266b8867a362cdf6023f1f9e045634"),
    "vitmatte-preprocessor": (f"{HF}/hustvl/vitmatte-base-composition-1k/resolve/main/preprocessor_config.json",
                              284, "0db558038b96a3f5c97e46d4ec8966fcc479e9aa58a391bca60b5094a5f7fee0"),
    "vitmatte-model": (f"{HF}/hustvl/vitmatte-base-composition-1k/resolve/main/pytorch_model.bin",
                       386836309, "b2521bcc4b719fb24611c39605b6642162fd7502e69b3cc846506ca921757b41"),
}


def test_template_lists_every_component():
    manifest = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    comps = {c["id"]: c for c in manifest["components"]}
    assert set(comps) == IDS
    for cid, c in comps.items():
        if c["kind"] == "code":
            continue
        assert c["size"] > 0, cid
        assert re.fullmatch(r"[0-9a-f]{64}", c["sha256"]), cid
        assert c.get("optional") == ("vitmatte" if cid.startswith("vitmatte") else None), cid
    for cid, (url, size, sha) in MODELS.items():
        assert (comps[cid]["url"], comps[cid]["size"], comps[cid]["sha256"]) == (url, size, sha), cid
    assert comps["comfyui"]["size"] == 2085169944
    assert comps["photocraft"]["size"] == 143135209


def test_build_fills_the_code_archive(tmp_path):
    from build_manifest import build_manifest
    z = tmp_path / "craftbar-0.2.0.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("a", "x")
    z.write_bytes(b"abc")
    m = build_manifest(TEMPLATE, "0.2.0", z)
    code = next(c for c in m["components"] if c["id"] == "craftbar")
    assert m["version"] == "0.2.0"
    assert code["url"].endswith("/releases/download/v0.2.0/craftbar-0.2.0.zip")
    assert code["size"] == 3
    assert code["sha256"] == hashlib.sha256(b"abc").hexdigest()


def test_package_version_is_semver():
    assert re.fullmatch(r"\d+\.\d+\.\d+", craftbar.__version__)


def test_requirements_lock_pins_every_dependency_with_hashes():
    import subprocess
    import tomllib
    lock = (ROOT / "requirements.lock").read_text(encoding="utf-8")
    entries = re.findall(r"^([A-Za-z0-9_.-]+)==([^\s\\]+)((?:\s*\\\s*--hash=sha256:[0-9a-f]{64})+)", lock, re.M)
    pinned = {name.lower().replace("_", "-") for name, _, _ in entries}
    requirement_lines = [l for l in lock.splitlines() if l and not l[0].isspace() and not l.startswith("#")]
    assert len(entries) == len(requirement_lines)          # every requirement: exact version + hashes
    deps = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    for dep in deps:
        assert re.match(r"[A-Za-z0-9_.-]+", dep).group(0).lower() in pinned, dep
    # shipped in the code zip (git archive): not export-ignored
    out = subprocess.run(["git", "check-attr", "export-ignore", "requirements.lock"], cwd=ROOT,
                         capture_output=True, text=True).stdout
    assert "export-ignore: set" not in out


def test_manifest_has_min_comfyui(tmp_path):
    from build_manifest import build_manifest
    z = tmp_path / "craftbar-0.2.0.zip"
    z.write_bytes(b"abc")
    assert build_manifest(TEMPLATE, "0.2.0", z)["min_comfyui"] == "0.46.0"
