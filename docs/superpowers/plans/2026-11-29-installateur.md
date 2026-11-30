# CraftBar web installer and updates — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A web installer `CraftBar-Setup.exe` (Inno Setup wizard) that downloads the latest CraftBar release and all its components straight into the chosen folder with detailed progress, plus one-click updates from the bar and an automated GitHub release.

**Architecture:** One PowerShell engine (`installer/engine.ps1`) does all the work from a JSON manifest (`components.json`) and reports progress in a small key=value file; the Inno Setup wizard only shows pages, launches the engine and draws its progress; `install.ps1` becomes a console front-end to the same engine; the bar checks GitHub for a newer release and relaunches the kept installer in update mode. A GitHub Actions workflow builds the code zip, the manifest and the installer on every `v*` tag.

**Tech Stack:** PowerShell 5.1 (engine), Inno Setup 6.7 (wizard, Pascal Script), Python 3.12 + pytest (tests drive the engine through `powershell.exe`), uv, 7zr, robocopy, GitHub Actions (`windows-latest`).

**Spec:** `docs/superpowers/specs/2026-11-29-installateur-design.md`

## Global Constraints

- Windows 10 (1803+) / 11; engine runs under Windows PowerShell 5.1 (no `??`, no PS7-only cmdlets; compute SHA-256 with .NET, not `Get-FileHash`; call `$env:SystemRoot\System32\curl.exe|tar.exe` explicitly if used).
- Nothing written to C: when the chosen folder is elsewhere: set `UV_CACHE_DIR=<D>\.uv\cache` and `UV_PYTHON_INSTALL_DIR=<D>\.uv\python` for every uv call; downloads go to `<D>\downloads`.
- Layout under the chosen folder `<D>`: `CraftBar\` (code + `.venv`), `ComfyUI\`, `PhotoCraft\`, `models\`, `downloads\`, `photocraft-bridge\`, `outputs\`, `logs\`, `.uv\`, `CraftBar-Setup.exe`.
- Pinned components: ComfyUI 0.46.0 (`ComfyUI_windows_portable_nvidia.7z`, 2085169944 bytes), PhotoCraft 0.23.1 (`photocraft-0.23.1-windows-x64-portable.zip`, 143135209 bytes), models exactly as listed in `install.ps1` today (URLs, sizes, SHA-256).
- Repository `lampshaaade/craftbar`, public. Stable installer URL: `https://github.com/lampshaaade/craftbar/releases/latest/download/CraftBar-Setup.exe`. Release assets: `CraftBar-Setup.exe`, `craftbar-<version>.zip`, `components.json` (no `engine.ps1`: the installer never downloads a script to run — antivirus revision).
- Versions `vMAJOR.MINOR.PATCH`; first public release `v0.1.0`; `craftbar.__version__` must equal the tag.
- Per-user install, no admin (`PrivilegesRequired=lowest`), fixed `AppId`.
- Wizard in French and English (Windows language); user-facing texts in the bar stay French.
- Preserve on update: `CraftBar\.venv`, `CraftBar\config.toml`, `photocraft-bridge\craftbar_settings.json`, models, `outputs\`.
- Never close PhotoCraft without asking the user to save first.

- Antivirus revision (spec, Révision 2026-11-29): the engine is bundled in the installer; nothing executable is downloaded by the installer; every built installer must pass a Windows Defender scan (`MpCmdRun.exe -Scan -ScanType 3 -File <exe>`) before it is published.

## Review Focus

- Connection drops in the middle of a 9 GB model → the next run resumes from the `.part` file (test in Task 2).
- Install folder with spaces and accents (`D:\Mes Logiciels\CraftBar é`) → every step works (test in Task 3).
- Re-running the installer on a complete install → no download, finishes in seconds (test in Task 3).
- Update while the bar and ComfyUI run from `<D>` → they are stopped before the code is replaced, settings and `config.toml` survive (test in Task 3).
- GitHub unreachable or rate-limited (60 unauthenticated requests/hour) → installer shows a clear "no connection / try later" message, the bar's update check stays silent (tests in Tasks 2 and 6).

---

## File structure

| File | Responsibility |
|---|---|
| `craftbar/__init__.py` | `__version__ = "0.1.0"` |
| `installer/components.json` | Manifest template: every component except the code archive's size/sha (filled at release) |
| `installer/build_manifest.py` | Release-time: fills version, code-zip URL, size, sha256 into a copy of the template |
| `installer/engine.ps1` | All install/update work, driven by a manifest, writing a progress file |
| `installer/craftbar.iss` | Inno Setup wizard: pages, default drive, checks, progress page, update mode, uninstall |
| `installer/lang/fr.isl`, `installer/lang/en.isl` | Custom wizard texts (CustomMessages) |
| `install.ps1` | Console front-end: runs the engine with the local manifest and prints progress |
| `craftbar/update.py` | Release check (GitHub API), version compare, dev-checkout detection, launch updater |
| `craftbar/app.py`, `craftbar/ui/*` | Update notice in the bar (dot on ⋯, menu item) |
| `.github/workflows/ci.yml`, `.github/workflows/release.yml` | Tests on push; build and publish on `v*` tags |
| `tests/test_manifest.py`, `tests/test_engine.py`, `tests/test_update.py`, `tests/engine_server.py` | Tests; `engine_server.py` is a local HTTP server with `Range` support and fault injection |

### Shared formats (used by Tasks 1–6)

**Manifest** (`components.json`):

```json
{
  "version": "0.1.0",
  "min_installer": 1,
  "components": [
    {"id": "craftbar", "label": "CraftBar", "kind": "code",
     "url": "https://github.com/lampshaaade/craftbar/releases/download/v0.1.0/craftbar-0.1.0.zip",
     "size": 0, "sha256": "", "dest": "CraftBar"},
    {"id": "comfyui", "label": "ComfyUI 0.46.0", "kind": "7z", "url": "…", "size": 2085169944, "sha256": "…",
     "dest": "ComfyUI", "marker": "python_embeded\\python.exe"},
    {"id": "photocraft", "label": "PhotoCraft 0.23.1", "kind": "zip", "url": "…", "size": 143135209, "sha256": "…",
     "dest": "PhotoCraft", "marker": "photocraft.exe", "app": "photocraft"},
    {"id": "qwen-diffusion", "label": "Qwen-Image 2.1 (image)", "kind": "file", "url": "…", "size": 7256787829,
     "sha256": "8144a0…", "dest": "models\\diffusion_models\\qwen_image_2.1_turbo_int8_convrot.safetensors"},
    {"id": "vitmatte-model", "label": "ViTMatte", "kind": "file", "optional": "vitmatte", "url": "…", "size": 386836309,
     "sha256": "b2521b…", "dest": "models\\vitmatte\\vitmatte-base-composition-1k\\pytorch_model.bin"}
  ]
}
```

`kind`: `code` (zip mirrored into `dest`, preserving `.venv` and `config.toml`), `7z` / `zip` (extracted into `dest` unless `dest\marker` exists), `file` (downloaded to `dest`). `optional`: a group name the user can switch off. `app: "photocraft"` marks the component whose replacement needs PhotoCraft closed.

**Progress file** (UTF-8, rewritten atomically: write `<file>.tmp` then rename):

```
state=running            # running | done | error | cancelled | need_close_photocraft
version=0.1.0
step=qwen-diffusion
file=Qwen-Image 2.1 (image)
file_done=4400000000
file_total=7256787829
speed=39845888           # bytes/s, smoothed over ~2 s
all_done=10300000000
all_total=23400000000
message=                 # French or English text, set on error / need_close_photocraft
item=craftbar|CraftBar|done
item=comfyui|ComfyUI 0.46.0|done
item=qwen-diffusion|Qwen-Image 2.1 (image)|running
item=sam|SAM 3.1|pending
```

Item states: `pending | running | done | skipped | error`. Cancel request: the file `<progress file>.cancel` exists.

**Engine command line:**

```
powershell -NoProfile -ExecutionPolicy Bypass -File engine.ps1 -Root <D> -Manifest <path-or-url>
  [-ProgressFile <path>] [-Skip <group,group>] [-NoModels] [-SevenZip <7zr.exe>] [-Uv <uv.exe>] [-Lang fr|en]
```

Exit codes: 0 done, 1 error, 2 cancelled, 3 need_close_photocraft. Defaults: `-ProgressFile <D>\logs\install-progress.txt`, `-SevenZip`/`-Uv` next to `engine.ps1`, else on PATH. Log: `<D>\logs\install.log`.

---

### Task 1: Version, manifest template and release-time manifest builder

**Files:**
- Modify: `craftbar/__init__.py`
- Create: `installer/components.json`, `installer/build_manifest.py`
- Test: `tests/test_manifest.py`

**Interfaces:**
- Produces: `craftbar.__version__: str`; `build_manifest(template: Path, version: str, zip_path: Path, repo: str = "lampshaaade/craftbar") -> dict` and CLI `python installer/build_manifest.py --version 0.1.0 --zip dist/craftbar-0.1.0.zip --out dist/components.json`.

- [ ] **Step 1: Write the failing tests** in `tests/test_manifest.py`:
  - `test_template_lists_every_component`: loading `installer/components.json` gives ids `{"craftbar","comfyui","photocraft","qwen-diffusion","qwen-text","qwen-vae","birefnet-hr","sam","lama","vitmatte-config","vitmatte-preprocessor","vitmatte-model"}`; every non-code component has `size > 0` and a 64-hex `sha256`; the three vitmatte ones have `optional == "vitmatte"`; sizes/sha of the models equal the values in `install.ps1` (parse them from that file).
  - `test_build_fills_the_code_archive(tmp_path)`: a 3-byte zip → manifest `version == "0.2.0"`, craftbar `url` ends with `/releases/download/v0.2.0/craftbar-0.2.0.zip`, `size == 3`, `sha256` equals hashlib of the file.
  - `test_package_version_is_semver`: `re.fullmatch(r"\d+\.\d+\.\d+", craftbar.__version__)`.
- [ ] **Step 2: Run** `.venv\Scripts\python -m pytest tests/test_manifest.py -v` — Expected: FAIL (no template / no `__version__`).
- [ ] **Step 3: Implement.** `__version__ = "0.1.0"`. Template with the shared manifest format; ComfyUI and PhotoCraft `sha256`: download both archives once into `H:\AI\downloads` and hash them (record the values; `install.ps1` gets them too in Task 4). `build_manifest`: copy template, set `version`, craftbar url/size/sha.
- [ ] **Step 4: Run** the tests — Expected: PASS; full suite still passes.
- [ ] **Step 5: Commit** `git add craftbar/__init__.py installer/components.json installer/build_manifest.py tests/test_manifest.py && git commit -m "Manifeste des composants et version"`

### Task 2: Engine core — downloads with resume, verification, progress file, cancel

**Files:**
- Create: `installer/engine.ps1` (core functions + `main` running only `kind: file` components in this task), `tests/engine_server.py`
- Test: `tests/test_engine.py`

**Interfaces:**
- Consumes: manifest format, progress-file format, engine command line (above).
- Produces: engine functions `Read-Manifest($PathOrUrl)`, `Save-Download($Url, $Dest, [long]$Size, $Sha)`, `Write-ProgressFile($State)`, `Test-CancelRequested()`; `tests/engine_server.py: serve(files: dict[str, bytes], drop_after: int | None = None, fail: int | None = None) -> (base_url, stop)` (Range-capable; `drop_after` closes the connection after N bytes of the first request; `fail` returns that HTTP status); pytest helper `run_engine(root, manifest, *args) -> (exit_code, progress: dict, items: list[tuple])` in `tests/test_engine.py`.

- [ ] **Step 1: Write the failing tests** (`tests/test_engine.py`, all on a local `engine_server`):
  - `test_downloads_and_verifies(tmp_path)`: two `file` components (100 kB, 1 kB) → exit 0, both files present with right bytes, progress `state=done`, `all_done == all_total`, both items `done`, no `.part` left.
  - `test_resumes_after_a_dropped_connection(tmp_path)`: `drop_after=40_000` on a 100 kB file → first run exit 1 with a `.part` of 40 000 bytes and `state=error`; second run exit 0 and the server log shows a `Range: bytes=40000-` request.
  - `test_bad_checksum_is_reported_and_removed(tmp_path)`: wrong sha → exit 1, `message` mentions the file name, no `.part` and no final file.
  - `test_existing_file_with_right_size_is_skipped(tmp_path)`: pre-placed file → item `done` without any request in the server log.
  - `test_cancel_request_stops_cleanly(tmp_path)`: slow server (sleep per chunk) + create `<progress>.cancel` after the first progress write → exit 2, `state=cancelled`, `.part` kept.
  - `test_unreachable_manifest_gives_a_clear_message(tmp_path)`: `-Manifest http://127.0.0.1:1/components.json` → exit 1, `message` contains "connexion" (fr) or "connection" (en with `-Lang en`).
- [ ] **Step 2: Run** `pytest tests/test_engine.py -v` — Expected: FAIL (no engine).
- [ ] **Step 3: Implement the engine core.** Downloads with `System.Net.HttpWebRequest` (`AddRange` when a `.part` exists, 1 MB buffer, progress written at most every 300 ms, speed smoothed over ~2 s, `Test-CancelRequested` between chunks), size then SHA-256 via `[Security.Cryptography.SHA256]` on a stream (state `item=…|running` with `file=` "Vérification…" during hashing), `.part` renamed on success. Manifest from a path or an `http(s)` URL (`WebClient.DownloadString`). French/English messages from a small table keyed by `-Lang`. Wrap `main` in try/catch → `state=error`, `message`, exit 1; everything also appended to `install.log`.
- [ ] **Step 4: Run** the tests — Expected: PASS.
- [ ] **Step 5: Commit** `git add installer/engine.ps1 tests/engine_server.py tests/test_engine.py && git commit -m "Moteur d'installation : téléchargements avec reprise, vérification, progression, annulation"`

### Task 3: Engine steps — code, Python env, ComfyUI, PhotoCraft, models, update safety

**Files:**
- Modify: `installer/engine.ps1`
- Test: `tests/test_engine.py`

**Interfaces:**
- Consumes: Task 2 functions; `craftbar/config.py` layout (root = parent of `CraftBar\`).
- Produces: steps in this order: `craftbar` (code) → `env` (pseudo-item "Environnement Python", runs `uv venv --python 3.12 <D>\CraftBar\.venv` and `uv pip install --python … -r <D>\CraftBar\pyproject.toml` with `UV_CACHE_DIR`/`UV_PYTHON_INSTALL_DIR`) → `comfyui` (+ pseudo-item "Configuration de ComfyUI": `extra_model_paths.yaml` as `install.ps1` writes it, junction `ComfyUI\ComfyUI\custom_nodes\craftbar_nodes` → `<D>\CraftBar\comfy_nodes\craftbar_nodes`) → `photocraft` → models (skipping groups in `-Skip`, all `file` components under `models\` when `-NoModels`). Before replacing code: stop processes whose command line contains `craftbar.app`, `craftbar.launch` or `<D>\ComfyUI` (`Get-CimInstance Win32_Process`). Before replacing PhotoCraft (only when its archive is newer than the installed one, i.e. marker missing or `<D>\PhotoCraft\.version` differs from the manifest label): if `photocraft.exe` from `<D>` runs → `state=need_close_photocraft`, exit 3.

- [ ] **Step 1: Write the failing tests:**
  - `test_code_update_keeps_venv_config_and_removes_old_files(tmp_path)`: `<D>\CraftBar` holds `.venv\marker`, `config.toml`, `old.py`; code zip holds `new.py` → after run: `new.py`, `.venv\marker`, `config.toml` present, `old.py` gone. Run with `-NoModels` and a manifest restricted to `craftbar` (env step skipped via `-Skip env` in tests).
  - `test_zip_component_extracts_once(tmp_path)`: a `zip` component with `marker` → extracted; second run: no request, item `done`.
  - `test_paths_with_spaces_and_accents(tmp_path)`: root `tmp_path / "Mes Logiciels" / "CraftBar é"` with code + one file component → exit 0, files in place.
  - `test_running_bar_is_stopped_before_the_code_is_replaced(tmp_path)`: start a `python -c "import time; time.sleep(60)"` process whose command line contains `craftbar.app` and `<D>`; run the engine → that process is gone, exit 0.
  - `test_photocraft_open_asks_to_close(tmp_path)`: a fake `<D>\PhotoCraft\photocraft.exe` (copy of `ping.exe` running `-n 30 127.0.0.1`) running and a manifest with a newer PhotoCraft label → exit 3, `state=need_close_photocraft`, message asks to save and close PhotoCraft.
  - `test_complete_install_rerun_downloads_nothing(tmp_path)`: second run of a full fake manifest → zero server requests besides the manifest, exit 0 in < 10 s.
- [ ] **Step 2: Run** the tests — Expected: FAIL.
- [ ] **Step 3: Implement the steps.** Code: download zip to `downloads\`, extract to `downloads\code-<version>\` (`System.IO.Compression.ZipFile`), then `robocopy <tmp> <D>\CraftBar /MIR /XD .venv /XF config.toml` (exit codes 0–7 = success), delete the temp folder. 7z: `& $SevenZip x <archive> -o<tmp> -y`, move the folder containing `dest\marker`'s parent into `dest`, delete archive. zip: extract into `dest`, write `dest\.version` with the label, delete archive. Junction with `New-Item -ItemType Junction` (replace a stale one).
- [ ] **Step 4: Run** the tests — Expected: PASS; full suite passes.
- [ ] **Step 5: Commit** `git commit -am "Moteur : étapes code, environnement, ComfyUI, PhotoCraft, modèles ; mise à jour sûre"` (add new test files).

### Task 4: `install.ps1` as console front-end of the engine

**Files:**
- Modify: `install.ps1`, `README.md` (development section)
- Test: `tests/test_engine.py`

**Interfaces:**
- Consumes: engine command line; `installer/components.json`.
- Produces: `install.ps1 [-Root] [-SkipModels] [-SkipViTMatte] [-Yes]` (same options as today minus `-NoShortcut`, which the wizard now owns; keeps creating the desktop shortcut) that runs `installer\engine.ps1 -Manifest installer\components.json` (code step skipped: it runs from a clone) and prints one line per finished item plus a single updating line for the current file.

- [ ] **Step 1: Write the failing test** `test_install_ps1_uses_the_engine(tmp_path)`: run `install.ps1 -Root <tmp> -SkipModels -Yes` against a fake manifest passed through a hidden `-Manifest` parameter and fake `7z`/`zip` components on `engine_server` → exit 0, output contains each item label followed by "OK".
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** the front-end (checks of today's `install.ps1` kept: NVIDIA, RAM, disk, licence prompt); the engine runs in a background job, the front-end polls the progress file every 500 ms.
- [ ] **Step 4: Run** the test, then `install.ps1 -SkipModels -Yes` on `H:\AI` — Expected: PASS, and on `H:\AI` every item reported already done.
- [ ] **Step 5: Commit** `git commit -am "install.ps1 : interface console du moteur"`

### Task 5: Inno Setup wizard

**Files:**
- Create: `installer/craftbar.iss`, `installer/lang/fr.isl`, `installer/lang/en.isl`, `installer/bootstrap.ps1`
- Test: manual + silent-install check (Step 4)

**Interfaces:**
- Consumes: engine command line, exit codes, progress-file format; release assets `components.json` and `engine.ps1` at `https://github.com/lampshaaade/craftbar/releases/latest/download/<name>`.
- Produces: `CraftBar-Setup.exe` built by `ISCC installer\craftbar.iss /DMyVersion=<x.y.z> /O<dist>`; command-line switches `/UPDATE` (skip welcome/licence/folder/options pages when a previous install exists), `/NOMODELS` (test only), standard `/DIR=`, `/SILENT`, `/VERYSILENT`, `/LOG=`; `INSTALLER_VERSION = 1` (compared with the manifest's `min_installer` by `bootstrap.ps1`).

- [ ] **Step 1: Install Inno Setup** `winget install --id JRSoftware.InnoSetup -e` (dev machine) and check `ISCC.exe` runs.
- [ ] **Step 2: Write `bootstrap.ps1`** (bundled): downloads the latest `engine.ps1` and `components.json` into `<D>\downloads` (falls back to the bundled engine only if GitHub is unreachable *and* a previous `components.json` exists there; otherwise writes `state=error` with the connection message), checks `min_installer`, then calls the downloaded engine with all its arguments. Covered by a pytest using `engine_server` serving both files (`test_bootstrap_runs_the_downloaded_engine`).
- [ ] **Step 3: Write `craftbar.iss`:**
  - `[Setup]`: `AppId={{8C2F6B1E-5D4A-4E7B-9A31-C0F7E2B4D915}`, `AppName=CraftBar`, `AppVersion={#MyVersion}`, `PrivilegesRequired=lowest`, `DefaultDirName={code:DefaultDir}`, `UsePreviousAppDir=yes`, `DisableProgramGroupPage=yes`, `OutputBaseFilename=CraftBar-Setup`, `UninstallDisplayIcon={app}\CraftBar-Setup.exe`, `LicenseFile=..\LICENSE`, `WizardStyle=modern`.
  - `[Languages]`: `fr` (French.isl + `lang\fr.isl`), `en` (Default.isl + `lang\en.isl`).
  - `[Files]`: `uv.exe`, `7zr.exe` (downloaded by the build into `installer\bin\`), `engine.ps1`, `bootstrap.ps1` → `{app}\setup\`.
  - `[Tasks]`: `desktopicon` (checked), `vitmatte` (checked, "Affinage des cheveux (ViTMatte, 0,4 Go)").
  - `[Icons]`: Start menu and (task) desktop "CraftBar" → `{app}\CraftBar\.venv\Scripts\pythonw.exe`, parameters `-m craftbar.launch`, working dir `{app}\CraftBar`, icon `{app}\PhotoCraft\photocraft.exe`.
  - Pages: welcome; licence (MIT); custom info page "Licences des composants" with an "J'ai lu et j'accepte" checkbox gating Next (texts from the README licence table); folder page with free space shown, Next refused under 30 GB; tasks; installing; **custom page "Téléchargement et installation des composants"** after `wpInstalling` (see spec mock-up): `TNewCheckListBox` of items with state glyphs, file label + `TNewProgressBar` + "x / y Go · vitesse · temps restant", global bar, Annuler button; engine started with `ShellExec(..., SW_HIDE, ewNoWait)`, progress read every 300 ms with a `SetTimer` callback (`CreateCallback`); Next enabled on `state=done`; on `error`: message + "Réessayer" (restarts the engine); on `need_close_photocraft`: message + "Réessayer"; Annuler writes the `.cancel` file and waits for `state=cancelled`. In silent mode the engine runs blocking from `CurStepChanged(ssPostInstall)` instead.
  - `DefaultDir`: fixed drive (`GetDriveType` = 3 via `kernel32.dll` import) with the most free space (`GetSpaceOnDisk64`), preferring any non-C: drive with ≥ 30 GB free → `<X>:\CraftBar`.
  - Checks on `InitializeSetup`: `nvidia-smi` missing → warning (continue allowed); after folder page: free space.
  - `ssPostInstall`: copy `{srcexe}` to `{app}\CraftBar-Setup.exe`.
  - Finish page: "Lancer CraftBar" checked.
  - Uninstall: `CurUninstallStepChanged(usUninstall)`: stop the bar/ComfyUI processes; delete `CraftBar`, `ComfyUI`, `PhotoCraft`, `.uv`, `downloads`, `logs`, `photocraft-bridge`, `setup`, `CraftBar-Setup.exe`; ask "Supprimer aussi les modèles (19 Go) ?" (default Yes) and "Supprimer aussi vos images (outputs) ?" (default No).
- [ ] **Step 4: Verify.** Build: `ISCC installer\craftbar.iss /DMyVersion=0.1.0 /Odist` → `dist\CraftBar-Setup.exe` exists. Until the first release exists, point the bootstrap at a local `engine_server` through the environment variable `CRAFTBAR_RELEASE_BASE` (also used by tests). Silent install: `dist\CraftBar-Setup.exe /VERYSILENT /NOMODELS /DIR="H:\AI\_setup_test" /LOG="H:\AI\_setup_test.log"` → exit 0, `H:\AI\_setup_test\CraftBar\craftbar\__init__.py`, `ComfyUI\python_embeded\python.exe`, `PhotoCraft\photocraft.exe`, `CraftBar-Setup.exe` present; run it interactively once to check every page and the progress page (screenshot to `H:\AI\outputs\checks\setup_*.png`); uninstall from Windows settings and check the folders are gone. Delete `H:\AI\_setup_test` afterwards.
- [ ] **Step 5: Commit** `git add installer && git commit -m "Installateur Inno Setup (assistant, page de progression, mode mise à jour, désinstallation)"`

### Task 6: Update check and one-click update in the bar

**Files:**
- Create: `craftbar/update.py`
- Modify: `craftbar/app.py` (check thread, payload, `Api.update_now`), `craftbar/ui/index.html`, `craftbar/ui/app.js`, `craftbar/ui/style.css`
- Test: `tests/test_update.py`, `tests/test_app.py`

**Interfaces:**
- Consumes: `craftbar.__version__`, `craftbar.config.PATHS`, `<D>\CraftBar-Setup.exe`.
- Produces: `latest_release(fetch=urlopen_json) -> dict | None` (`{"version": "0.2.0", "title": str, "url": str}`, `None` on any error or rate limit), `is_newer(candidate: str, current: str) -> bool`, `is_dev_checkout(repo: Path) -> bool` (a `.git` exists), `updater_path(paths) -> Path` (`paths.root / "CraftBar-Setup.exe"`), `start_update(paths) -> bool` (runs it with `/UPDATE`, returns False if missing); state payload key `"update": {"version", "title"}` or absent; `Api.update_now()`.

- [ ] **Step 1: Write the failing tests:**
  - `test_is_newer`: `("0.2.0","0.1.0")` True; `("0.1.0","0.1.0")` False; `("0.10.0","0.9.3")` True; `("v0.2.0","0.1.0")` True.
  - `test_latest_release_parses_github` with a fake fetch returning `{"tag_name": "v0.2.0", "name": "Agrandisseur", "html_url": "…"}`.
  - `test_latest_release_is_none_when_github_fails` (fetch raises `URLError`) and `…_when_rate_limited` (fetch raises `HTTPError` 403).
  - `test_dev_checkout_never_offers_updates(tmp_path)`.
  - `test_app_pushes_the_update_notice` (`tests/test_app.py`): App with `update_info = {"version": "0.2.0", "title": "x"}` → the next pushed payload contains it.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.** A daemon thread started from `main()` next to the poll thread checks once at start, then every 24 h, skipped when `is_dev_checkout(REPO)`; `User-Agent: CraftBar/<version>` header, nothing else sent. UI: a blue dot on the ⋯ button when `update` is present; menu item "Mise à jour vers v0.2.0 disponible — installer" → `api().update_now()`; `update_now` calls `start_update`, then closes the bar (the installer relaunches it).
- [ ] **Step 4: Run** the tests — Expected: PASS; full suite passes; restart the bar on `H:\AI` and check (dev checkout) no dot appears.
- [ ] **Step 5: Commit** `git commit -am "Barre : avis de mise à jour et mise à jour en un clic"` (add new files).

### Task 7: CI, release workflow and README

**Files:**
- Create: `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `installer/fetch_tools.ps1`
- Modify: `README.md`, `.gitignore` (`dist/`, `installer/bin/`)

**Interfaces:**
- Consumes: `build_manifest.py` CLI, `ISCC` command line, `fetch_tools.ps1` (downloads `uv.exe` from the pinned uv release zip and `7zr.exe` into `installer\bin\`).
- Produces: on push/PR: unit tests on `windows-latest`; on tag `v*`: tests → check tag == `v` + `__version__` → `git archive --format=zip -o dist/craftbar-<v>.zip HEAD` → `build_manifest.py` → `fetch_tools.ps1` → `choco install innosetup -y` → `ISCC … /DMyVersion=<v> /Odist` → `gh release create v<v> dist/CraftBar-Setup.exe dist/craftbar-<v>.zip dist/components.json installer/engine.ps1 --title "CraftBar <v>" --notes-file …` (release notes from the tag message).

- [ ] **Step 1: Write the workflows and `fetch_tools.ps1`;** run `fetch_tools.ps1` and the full release sequence locally into `dist\` (without `gh release`) — Expected: the four assets in `dist\`, manifest sha of the zip matches.
- [ ] **Step 2: README:** install section becomes "Download `CraftBar-Setup.exe` (stable link), run it, SmartScreen: *More info → Run anyway*"; updates section; `install.ps1` moves to "Development / command line"; "Publishing a version: bump `__version__`, tag `vX.Y.Z`, push the tag".
- [ ] **Step 3: Commit** `git add .github installer/fetch_tools.ps1 README.md .gitignore && git commit -m "CI, publication automatique des versions, README"`

### Task 7b: First-launch tutorial (spec `docs/superpowers/specs/2026-11-29-tutoriel-design.md`)

**Files:**
- Create: `craftbar/ui/tutorial.html`, `craftbar/ui/tutorial.js`, `craftbar/ui/tutorial.css`
- Modify: `craftbar/app.py` (open/close the tutorial window, first-launch trigger, `Api.show_tutorial`, `Api.tutorial_done`), `craftbar/ui/index.html` + `app.js` (menu item "Revoir le tutoriel")
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: `_load_settings()` / `_save_settings(**values)` in `craftbar/app.py`; `photocraft_hwnd()`; the bar's owner logic (`GWLP_HWNDPARENT`).
- Produces: `App.maybe_show_tutorial(st)` (opens it once when `st.foreground` and `tutorial_done` is not set), `App.open_tutorial()` (creates or focuses the single tutorial window, centred on PhotoCraft's window), `Api.show_tutorial()`, `Api.tutorial_done()` (saves `tutorial_done=True`, closes the window).

- [ ] **Step 1: Write the failing tests** (`tests/test_app.py`): `test_tutorial_opens_once_on_first_launch` (settings in `tmp_path`, `open_tutorial` monkeypatched to count; two ticks with PhotoCraft in front → 1 call; none when PhotoCraft is not in front); `test_tutorial_not_shown_again_once_done` (`tutorial_done` saved → 0 calls); `test_menu_reopens_the_tutorial` (`Api.show_tutorial()` → 1 call even when done).
- [ ] **Step 2: Run** `pytest tests/test_app.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** the window (pywebview `create_window` from the GUI thread, frameless, 560 × 440, dark style shared with `style.css`) and the six pages with the spec's texts and simple inline SVG sketches; keyboard ←/→/Échap; the menu item in `index.html`.
- [ ] **Step 4: Run** the tests, then restart the bar with `craftbar_settings.json` lacking `tutorial_done` and check by screenshot (each page to `H:\AI\outputs\checks\tutorial_<n>.png`) that it opens over PhotoCraft, navigates, closes and does not come back; reopen from the menu.
- [ ] **Step 5: Commit** `git commit -am "Tutoriel au premier lancement, à revoir depuis le menu"` (add new files).

### Task 8: Publish v0.1.0 and verify from the release

**Files:** none new.

- [ ] **Step 1:** `gh repo create lampshaaade/craftbar --public --source H:\AI\Assistant --remote origin --description "A local, Photoshop-style AI bar for PhotoCraft, powered by ComfyUI"`; push `main` (merge `feature/barre-ia` into `main` first) — Expected: CI green.
- [ ] **Step 2:** `git tag -a v0.1.0 -m "Première version publique"` and push the tag — Expected: release workflow green, release `v0.1.0` with the four assets; `https://github.com/lampshaaade/craftbar/releases/latest/download/CraftBar-Setup.exe` downloads.
- [ ] **Step 3:** Download that installer and run `/VERYSILENT /NOMODELS /DIR="H:\AI\_release_test"` — Expected: exit 0, code version 0.1.0 in place; then run it again with `/UPDATE` — Expected: nothing downloaded; uninstall; delete the test folder.
- [ ] **Step 4:** Report the release URL and the stable installer link to the user.
