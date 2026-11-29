# CraftBar: a local, Photoshop-style AI bar for PhotoCraft

A contextual task bar that sits on [PhotoCraft](https://github.com/storytold/photocraft) (the open-source,
Photoshop-like image editor) and runs generative AI **locally** through [ComfyUI](https://github.com/Comfy-Org/ComfyUI):
no browser, no cloud, no account. It follows what you do in PhotoCraft (selection, crop tool, generated
layer) and offers the matching actions, like Photoshop's contextual task bar.

*En français plus bas.*

## What it does

| Action | When | How |
|---|---|---|
| **Select subject** / **Remove background** | no selection | BiRefNet HR-matting at 2048 px, then hair-safe cleaning, colour-based correction of the soft edge on plain backgrounds, background seen through jewellery and between fingers opened, colour decontamination |
| **Generative fill** | a selection | Qwen-Image 2.1 Turbo fills the selection, aware of its surroundings |
| **Remove object** | a rough selection around an object | SAM 3.1 finds the object, its shadows, glows and flares are found too, LaMa erases, tone and grain are matched |
| **Generative expand** | the crop tool, or presets (+25 %, 1:1, 16:9...) | Qwen-Image extends the canvas |
| **Generate background** | a cut-out layer | a new background behind it, laid out around the subject; the new layer holds the background only |
| **Harmonize colours** | a subject over a background | subject to background or the reverse (density, contrast, white balance, saturation), as adjustment layers |
| **Generate image** | anytime | text to image |

Every generation gives 1 or 3 variants (chosen next to the prompt) that you browse with ‹ ›, like Photoshop's
generative layers; selecting the layer again brings its variants back.

## Requirements

- Windows 10 (1803+) or 11
- An NVIDIA GPU with **10 GB of VRAM or more** (developed on an RTX 3080 10 GB) and a recent driver
- **32 GB of RAM**
- About **30 GB** of free disk space (models ~20 GB, ComfyUI ~6 GB)

## Install

```powershell
git clone https://github.com/lampshaaade/craftbar.git C:\AI\CraftBar
cd C:\AI\CraftBar
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

The installer puts everything next to the repository folder (`C:\AI\ComfyUI`, `C:\AI\PhotoCraft`,
`C:\AI\models`...), downloads ComfyUI portable, PhotoCraft portable and the models (each file checked against its
SHA-256), creates the bar's Python environment with [uv](https://docs.astral.sh/uv/), links the bar's ComfyUI
nodes, and creates a **PhotoCraft CraftBar** shortcut on the desktop. It can be run again at any time: finished
downloads are kept and interrupted ones resume.

Options: `-Root D:\Somewhere` (install elsewhere), `-SkipModels`, `-SkipViTMatte`, `-NoShortcut`, `-Yes`.

## Use

Start **PhotoCraft CraftBar**. It opens PhotoCraft with its control channel, and the bar; ComfyUI starts hidden in the
background (the first generation takes longer while the models load). Make a selection, pick the crop tool or
select a cut-out layer: the bar shows what can be done there. The **⋯** menu has the canvas-expansion presets,
the number of variants, the colour harmonization panel and a few settings.

Typical times on an RTX 3080 10 GB: generative fill ~22 s (+8 s per extra variant), background ~24 s,
remove background ~8 s, remove object ~45 s.

## Configuration

By default every folder sits next to the repository. To move them, create `config.toml` at the repository root
(the installer does it for `-Root`) or set `CRAFTBAR_ROOT`:

```toml
root = "D:/AI"
[paths]              # optional, one folder at a time
comfy = "E:/ComfyUI"
models = "E:/models"
```

Keys: `comfy`, `models`, `photocraft`, `bridge` (PhotoCraft's automation folder), `outputs`, `logs`.
Logs: `<root>/logs/comfyui.log`, `<root>/logs/craftbar.err` (`CRAFTBAR_DEBUG=1` adds `craftbar.log`).

## How it works

- `craftbar/pc.py`: client for PhotoCraft's JSON control channel (127.0.0.1:7878): pixels in and out,
  selections, masks, layers, crop.
- `craftbar/comfy.py`: ComfyUI client (hidden start, upload, run with progress, cancel); `workflows/*.json` are
  API-format workflows with `$PLACEHOLDERS`.
- `craftbar/actions.py`: the actions and their variants; `matte.py` (cut-outs), `remove.py` (object removal),
  `adjust.py` / `color.py` (harmonization), `geometry.py` (crops, expansion, bar placement).
- `craftbar/app.py` + `craftbar/ui/`: the bar window (pywebview), owned by PhotoCraft's window.
- `craftbar/launch.py`: starts PhotoCraft with its control channel, then the bar.
- `comfy_nodes/craftbar_nodes/`: ComfyUI nodes for high-resolution matting, ViTMatte and LaMa.

PhotoCraft 0.23.1 does not report the canvas position nor the pending crop frame; the bar estimates the first
from the window, zoom and view centre, and recovers the second by committing the crop and locating the old image
(design notes in `docs/`, written in French).

## Development

`install.ps1` is the console front-end of the install engine `installer\engine.ps1` (the same engine as the
CraftBar-Setup wizard): it runs it with `installer\components.json`, the code step skipped because it runs from a
clone, and prints one line per finished item. The engine's tests (`tests/test_engine*.py`) also cover it
(`-Manifest` and `-Repo` are hidden test parameters).

```powershell
uv pip install --python .venv\Scripts\python.exe pytest pyflakes
.venv\Scripts\python -m pytest            # unit tests, no PhotoCraft or ComfyUI needed
.venv\Scripts\python -m pytest -m live    # real tests: PhotoCraft (7878) and ComfyUI (8188) running;
                                          # they only open and close their own live_* documents
```

## Licences

The bar's code is under the MIT licence (`LICENSE`). It downloads and uses third-party software and models, each
under its own licence; **read them before use**, especially for commercial use:

| Component | Licence |
|---|---|
| [PhotoCraft](https://github.com/storytold/photocraft) | MIT or Apache-2.0 |
| [ComfyUI](https://github.com/Comfy-Org/ComfyUI) | GPL-3.0 |
| [Qwen-Image 2.1](https://huggingface.co/Qwen/Qwen-Image-2.1) (Comfy-Org repackage) | [qwen-research](https://huggingface.co/Qwen/Qwen-Image-2.1/blob/main/LICENSE) |
| [SAM 3.1](https://huggingface.co/Comfy-Org/sam3.1) | SAM licence (Meta) |
| [BiRefNet HR-matting](https://huggingface.co/ZhengPeng7/BiRefNet_HR-matting) | MIT |
| [LaMa](https://github.com/advimman/lama) (big-lama) | Apache-2.0 |
| [ViTMatte](https://huggingface.co/hustvl/vitmatte-base-composition-1k) | Apache-2.0 |

The test image `tests/fixtures/cat.png` was generated with Qwen-Image 2.1.

---

## En français

**CraftBar** est une barre contextuelle façon Photoshop pour PhotoCraft, qui fait tourner l'IA générative **en
local** via ComfyUI : remplissage génératif, suppression d'objet, extension de la toile, détourage, nouvel
arrière-plan, harmonisation des couleurs, génération d'image, avec 1 ou 3 variantes à parcourir.

Installation : cloner le dépôt, puis lancer `powershell -ExecutionPolicy Bypass -File .\install.ps1`. Il faut
Windows, une carte NVIDIA de 10 Go de mémoire vidéo ou plus, 32 Go de mémoire vive et environ 30 Go d'espace
disque. Ensuite, lancer le raccourci **PhotoCraft CraftBar** du bureau.

Les modèles sont téléchargés depuis leurs sources officielles et restent soumis à leurs propres licences
(voir le tableau ci-dessus) ; celle de Qwen-Image 2.1 limite notamment l'usage commercial.
