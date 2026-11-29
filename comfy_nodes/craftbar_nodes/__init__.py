"""CraftBar nodes for ComfyUI (matting, ViTMatte, LaMa).

- CraftBar_RemoveBackgroundHR: ComfyUI's own BiRefNet runner, at a chosen resolution (BiRefNet_HR-matting
  is trained at 2048 px; the built-in node always runs 1024) and normalisation.
- CraftBar_ViTMatteRefine: recomputes alpha in the edge band only (trimap from the mask) with ViTMatte,
  tile by tile so a 10 GB card copes with large images.
"""
from __future__ import annotations

import os
import sys

import numpy as np
import torch

sys.path.insert(0, os.path.dirname(__file__))
from plan import make_trimap, merge_tiles, tile_plan  # noqa: E402
from lama import CraftBar_LamaInpaint  # noqa: E402

import comfy.model_management as mm  # noqa: E402
import folder_paths  # noqa: E402

IMAGENET = ([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])


class CraftBar_RemoveBackgroundHR:
    CATEGORY = "image/background removal"
    RETURN_TYPES = ("MASK",)
    FUNCTION = "run"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "bg_removal_model": ("BACKGROUND_REMOVAL",),
            "image": ("IMAGE",),
            "resolution": ("INT", {"default": 2048, "min": 512, "max": 4096, "step": 32}),
            "normalize": (["none", "imagenet"], {"default": "imagenet"}),
        }}

    def run(self, bg_removal_model, image, resolution, normalize):
        m = bg_removal_model
        saved = (m.image_size, m.image_mean, m.image_std)
        try:
            m.image_size = resolution
            if normalize == "imagenet":
                m.image_mean, m.image_std = IMAGENET
            return (m.encode_image(image),)
        finally:
            m.image_size, m.image_mean, m.image_std = saved


_VITMATTE = {}


def _vitmatte_dir():
    for base in folder_paths.get_folder_paths("background_removal") + [folder_paths.models_dir]:
        for cand in (os.path.join(os.path.dirname(base.rstrip("/\\")), "vitmatte", "vitmatte-base-composition-1k"),
                     os.path.join(base, "vitmatte", "vitmatte-base-composition-1k")):
            if os.path.isfile(os.path.join(cand, "config.json")):
                return cand
    raise FileNotFoundError("ViTMatte model not found (expected models/vitmatte/vitmatte-base-composition-1k)")


def _load_vitmatte(device):
    if "model" not in _VITMATTE:
        from transformers import VitMatteForImageMatting, VitMatteImageProcessor
        path = _vitmatte_dir()
        _VITMATTE["proc"] = VitMatteImageProcessor.from_pretrained(path)
        _VITMATTE["model"] = VitMatteForImageMatting.from_pretrained(path).eval()
    model = _VITMATTE["model"].to(device)
    return _VITMATTE["proc"], model


class CraftBar_ViTMatteRefine:
    CATEGORY = "image/background removal"
    RETURN_TYPES = ("MASK",)
    FUNCTION = "run"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "image": ("IMAGE",),
            "mask": ("MASK",),
            "band": ("INT", {"default": 0, "min": 0, "max": 128, "tooltip": "edge band in px (0 = auto)"}),
            "tile": ("INT", {"default": 768, "min": 256, "max": 2048, "step": 32}),
        }}

    def run(self, image, mask, band, tile):
        device = mm.get_torch_device()
        mm.free_memory(2.5 * 1024 ** 3, device)  # ask ComfyUI to make room (Qwen may sit in VRAM)
        proc, model = _load_vitmatte(device)
        outs = []
        try:
            for b in range(image.shape[0]):
                img = (image[b].cpu().numpy() * 255).clip(0, 255).astype(np.uint8)
                m = (mask[min(b, mask.shape[0] - 1)].cpu().numpy() * 255).clip(0, 255).astype(np.uint8)
                h, w = m.shape
                bw = band or max(6, round(0.008 * max(h, w)))
                tri = make_trimap(m, bw)
                tiles = tile_plan(tri, tile=tile, overlap=64)
                results = []
                for y0, x0, y1, x1 in tiles:
                    inputs = proc(images=img[y0:y1, x0:x1], trimaps=tri[y0:y1, x0:x1], return_tensors="pt")
                    with torch.no_grad(), torch.autocast(device.type, dtype=torch.float16,
                                                         enabled=device.type == "cuda"):
                        a = model(pixel_values=inputs["pixel_values"].to(device)).alphas
                    results.append(a[0, 0, : y1 - y0, : x1 - x0].float().cpu().numpy())
                outs.append(torch.from_numpy(merge_tiles(tri, tiles, results).astype(np.float32) / 255.0))
        finally:
            _VITMATTE["model"].to("cpu")  # give the VRAM back to the generation models
            mm.soft_empty_cache()
        return (torch.stack(outs),)


NODE_CLASS_MAPPINGS = {
    "CraftBar_RemoveBackgroundHR": CraftBar_RemoveBackgroundHR,
    "CraftBar_ViTMatteRefine": CraftBar_ViTMatteRefine,
    "CraftBar_LamaInpaint": CraftBar_LamaInpaint,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "CraftBar_RemoveBackgroundHR": "CraftBar · Remove Background (HR)",
    "CraftBar_ViTMatteRefine": "CraftBar · ViTMatte edge refine",
    "CraftBar_LamaInpaint": "CraftBar · LaMa inpaint (remove)",
}
