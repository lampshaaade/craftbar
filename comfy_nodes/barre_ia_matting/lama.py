"""LaMa (big-lama TorchScript) inpainting node: fills the masked area from its surroundings, without
inventing new objects (the usual engine behind "remove object" tools)."""
from __future__ import annotations

import os

import numpy as np
import torch
import torch.nn.functional as F

import comfy.model_management as mm
import folder_paths

_LAMA = {}


def _lama_path():
    for base in folder_paths.get_folder_paths("background_removal") + [folder_paths.models_dir]:
        for cand in (os.path.join(os.path.dirname(base.rstrip("/\\")), "inpaint", "big-lama.pt"),
                     os.path.join(base, "inpaint", "big-lama.pt")):
            if os.path.isfile(cand):
                return cand
    raise FileNotFoundError("LaMa model not found (expected models/inpaint/big-lama.pt)")


class BarreIA_LamaInpaint:
    CATEGORY = "image/inpaint"
    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "run"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"image": ("IMAGE",), "mask": ("MASK",)}}

    def run(self, image, mask):
        device = mm.get_torch_device()
        mm.free_memory(1.5 * 1024 ** 3, device)
        if "model" not in _LAMA:
            _LAMA["model"] = torch.jit.load(_lama_path(), map_location="cpu").eval()
        model = _LAMA["model"].to(device)
        outs = []
        try:
            for b in range(image.shape[0]):
                img = image[b].permute(2, 0, 1)[None].float().to(device)          # 1,3,H,W in 0..1
                m = mask[min(b, mask.shape[0] - 1)][None, None].float().to(device)
                m = (m > 0.5).float()
                h, w = img.shape[-2:]
                ph, pw = (-h) % 8, (-w) % 8                                         # LaMa needs multiples of 8
                img_p = F.pad(img, (0, pw, 0, ph), mode="reflect")
                m_p = F.pad(m, (0, pw, 0, ph), mode="constant", value=0)
                with torch.no_grad():
                    res = model(img_p, m_p)[:, :, :h, :w].clamp(0, 1)
                res = res * m + img * (1 - m)                                       # untouched outside the mask
                outs.append(res[0].permute(1, 2, 0).cpu())
        finally:
            _LAMA["model"].to("cpu")
            mm.soft_empty_cache()
        return (torch.stack(outs),)
