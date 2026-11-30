<p align="center">
  <img src="docs/images/banner.svg" alt="CraftBar: Photoshop-style AI tools for PhotoCraft, running locally on your GPU" width="100%">
</p>

# CraftBar: a local, Photoshop-style AI bar for PhotoCraft

A contextual task bar that sits on [PhotoCraft](https://github.com/storytold/photocraft) (the open-source,
Photoshop-like image editor) and runs generative AI **locally** through [ComfyUI](https://github.com/Comfy-Org/ComfyUI):
no browser, no cloud, no account. It follows what you do in PhotoCraft (selection, crop tool, generated
layer) and offers the matching actions, like Photoshop's contextual task bar.

*En français plus bas.*

## See it in action

<details open>
<summary><b>Remove background, then a new background behind the subject</b> (7 s + 28 s)</summary>
<br>
Curls and loose hairs kept, colours of the old wall removed from the edges, then a generated terrace laid out
around her.
<br><br>
<img src="docs/images/example-cutout.jpg" alt="Remove background, then generate a background" loading="lazy">
</details>

<details>
<summary><b>Generative fill</b>: a cup replaced by a plant (29 s)</summary>
<br>
A rough selection around the cup, prompt <i>"a small potted succulent"</i>: the new object gets the table's
perspective, light and shadow.
<br><br>
<img src="docs/images/example-fill.jpg" alt="Generative fill" loading="lazy">
</details>

<details>
<summary><b>Remove object</b>: the cat's bowl erased (15 s)</summary>
<br>
A rough selection around the bowl: the bowl is found and erased, the table edge and the wall behind are rebuilt.
<br><br>
<img src="docs/images/example-remove.jpg" alt="Remove object" loading="lazy">
</details>

<details>
<summary><b>Generative expand</b>: a square shot made wide (33 s)</summary>
<br>
The <i>16:9</i> preset of the <b>⋯</b> menu extends the canvas on both sides.
<br><br>
<img src="docs/images/example-expand.jpg" alt="Generative expand" loading="lazy">
</details>

<sub>All the pictures in these examples were generated with Qwen-Image 2.1 and then edited by CraftBar itself, one variant each,
default settings, on an RTX 3080 10 GB; the results are shown as they came out. Some cases still fail: a large
object on a very textured surface can leave a blurred or grainy patch, and the eraser aims at the centre of the selection, so
it misses ring-shaped objects (a lifebuoy, a tyre).</sub>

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

1. Download **[CraftBar-Setup.exe](https://github.com/lampshaaade/craftbar/releases/latest/download/CraftBar-Setup.exe)**
   and run it. No administrator rights needed; the wizard is in French or English (your Windows language).
2. Pick the folder (a disk with about 30 GB free): the wizard downloads ComfyUI, PhotoCraft and the models (each
   file checked against its SHA-256), creates the bar's Python environment and a **CraftBar** shortcut (Start menu, and desktop if ticked).
   An interrupted download resumes when you run the installer again.

**Already using ComfyUI Desktop?** The wizard finds it and offers to use it instead of installing a second ComfyUI
(version 0.46 or newer): CraftBar only adds its nodes, starts that ComfyUI hidden when you use the bar, and switches
to Desktop's own server when you open the app. The models go to Desktop's model folder, and those you already have
are not downloaded again.

**Windows warnings.** The installer is not code-signed yet, so Windows SmartScreen may show "Windows protected your
PC": click **More info**, then **Run anyway**. Some antivirus programs may also flag a new, unsigned installer; this
is a false positive: the installer never runs a downloaded script during setup, every component listed in
`components.json` is checked against its SHA-256, and the bar's Python packages come from PyPI with pinned hashes
(`requirements.lock`). You can
[submit it as a false positive](https://www.microsoft.com/wdsi/filesubmission) to Microsoft.

## Updates

When a new version is out, a blue dot appears on the **⋯** menu of the bar: open it and click the update entry,
one click. Your settings, models and outputs are kept.

On first launch, a short tutorial shows the bar's main actions; it can be replayed from the **⋯** menu.

## Use

Start **CraftBar** (Start menu or desktop shortcut). It opens PhotoCraft with its control channel, and the bar; ComfyUI starts hidden in the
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

## Development / command line

From a clone, `install.ps1` installs without the wizard:

```powershell
git clone https://github.com/lampshaaade/craftbar.git C:\AI\CraftBar
cd C:\AI\CraftBar
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

It creates a **PhotoCraft CraftBar** shortcut. Options: `-Root D:\Somewhere` (install elsewhere), `-SkipModels`, `-SkipViTMatte`, `-NoShortcut`, `-Yes`.
It puts everything next to the repository folder (`C:\AI\ComfyUI`, `C:\AI\PhotoCraft`, `C:\AI\models`...).
It can be run again at any time.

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

### Publishing a version

Bump `__version__` in `craftbar/__init__.py` (and `pyproject.toml`), commit, tag `vX.Y.Z` (the tag message becomes
the release notes) and push the tag. The `Release` workflow runs the tests, checks the tag equals `__version__`
and the `pyproject.toml` version, builds the code zip, `components.json` and `CraftBar-Setup.exe` (Inno Setup
6.7.1), scans the installer with Windows Defender (any failure stops the release), then a separate job with write
access publishes the release. Afterwards, submit `CraftBar-Setup.exe` to
https://www.microsoft.com/wdsi/filesubmission so that SmartScreen and Defender learn it.

When the dependencies in `pyproject.toml` change, regenerate the lock the installer uses:
`uv pip compile pyproject.toml --generate-hashes --python-version 3.12 --python-platform x86_64-pc-windows-msvc -o requirements.lock`.

Local dry run: `installer\fetch_tools.ps1`, then `git archive`, `installer\build_manifest.py` and
`ISCC installer\craftbar.iss /DMyVersion=X.Y.Z /Odist`.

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
arrière-plan, harmonisation des couleurs, génération d'image, avec 1 ou 3 variantes à parcourir. Les exemples
en images, plus haut, montrent de vrais résultats de la barre (sans retouche).

Installation : télécharger `CraftBar-Setup.exe` (lien ci-dessus) et le lancer ; si Windows SmartScreen avertit,
cliquer sur « Informations complémentaires » puis « Exécuter quand même » (l'installateur n'est pas encore signé,
certains antivirus peuvent aussi le signaler à tort). Les mises à jour se font en un clic depuis le menu **⋯**. Il faut
Windows, une carte NVIDIA de 10 Go de mémoire vidéo ou plus, 32 Go de mémoire vive et environ 30 Go d'espace
disque. Ensuite, lancer le raccourci **CraftBar** (menu Démarrer ou bureau). Si ComfyUI Desktop (0.46 ou plus
récent) est déjà installé, l'installateur propose de s'en servir au lieu d'installer un second ComfyUI : les
modèles vont dans son dossier de modèles et ceux déjà présents ne sont pas retéléchargés.

Les modèles sont téléchargés depuis leurs sources officielles et restent soumis à leurs propres licences
(voir le tableau ci-dessus) ; celle de Qwen-Image 2.1 limite notamment l'usage commercial.
