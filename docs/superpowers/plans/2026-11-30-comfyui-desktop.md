# CraftBar sur ComfyUI Desktop — plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** quand ComfyUI Desktop est installé, CraftBar l'utilise (lancé caché par la barre) au lieu d'installer
son propre ComfyUI, avec ses modèles rangés chez Desktop ou chez CraftBar au choix.

**Architecture:** détection et installation côté installateur en PowerShell (`installer/desktop.ps1`, partagé
par `bootstrap.ps1` et `engine.ps1`, et une page de l'assistant Inno) ; côté barre, `craftbar/desktop.py` lit
les réglages de Desktop et construit la commande de lancement caché, `ComfyClient` sait s'il possède le serveur
ou utilise celui de Desktop.

**Tech Stack:** Python 3.12 (barre, pytest), Windows PowerShell 5.1 (moteur, testé via pytest), Inno Setup 6.7.1.

**Spec:** `docs/superpowers/specs/2026-11-30-comfyui-desktop-design.md`

## Global Constraints

- Version minimale de ComfyUI : `0.46.0` (`min_comfyui` dans `components.json`, ajouté par `build_manifest.py`).
- Réglages Desktop : dossier `%APPDATA%\Comfy Desktop` (`installations.json`, `settings.json`,
  `instance-model-paths\<id>.yaml`) ; surchargeable par le paramètre `-DesktopConfig` (moteur, bootstrap) et
  l'argument `config_dir` (Python) pour les tests.
- Installation Desktop valide : `status == "installed"`, `<installPath>\ComfyUI\main.py` et
  `<installPath>\ComfyUI\.venv\Scripts\python.exe` existent. Version = `comfyVersion.baseTag`, sinon
  `comfyVersionTag`, sans le `v`.
- Jamais : écrire dans le Python de Desktop, modifier un fichier de `%APPDATA%\Comfy Desktop`, tuer un serveur
  que la barre n'a pas lancé, écraser un modèle existant.
- Lancement caché (cwd `<installPath>`) : `<installPath>\ComfyUI\.venv\Scripts\python.exe -s ComfyUI\main.py
  --extra-model-paths-config <yaml Desktop> [--extra-model-paths-config <yaml CraftBar>] --input-directory
  <inputDir> --output-directory <outputDir> --port 8188`, `CREATE_NO_WINDOW`, journal `<logs>\comfyui.log`.
- Les textes visibles sont en français et en anglais (`installer/lang/fr.isl`, `en.isl`) ; la barre est en
  français.
- Fichiers PowerShell : UTF-8 avec BOM, CRLF (comme l'existant) ; Python : CRLF.

## Review Focus

- `installations.json` absent, vide, illisible ou avec une installation supprimée du disque → mode normal, aucun
  plantage (Task 1 : `test_detect_ignores_broken_or_missing_installs`).
- Chemins avec espaces et accents (`E:\Mes modèles\ComfyUI`) dans `installPath`, yaml et dossiers de modèles
  (Task 1 et Task 3 : chemins de test avec `" é"`).
- Desktop ouvert **sur un autre port** pendant que la barre démarre → la barre l'utilise et ne lance rien
  (Task 5 : `test_running_server_port_reads_the_port_of_that_install_only`).
- Réinstallation / mise à jour dans le même dossier en mode Desktop : la jonction existe déjà, les modèles sont
  déjà là, `config.toml` a déjà le bloc → rien en double (Task 3 : `test_desktop_rerun_changes_nothing`).
- Désinstallation : la jonction `craftbar_nodes` est retirée **sans** supprimer les fichiers qu'elle cible ni
  rien d'autre dans `custom_nodes` (Task 4, vérification manuelle décrite).

---

### Task 1: Détection de Desktop et recherche de modèles (PowerShell)

**Files:**
- Create: `installer/desktop.ps1`
- Test: `tests/test_desktop_ps.py`

**Interfaces:**
- Produces (dot-sourcés) :
  - `Get-DesktopInstalls([string]$ConfigDir) -> object[]` ; chaque objet : `Id, Name, InstallPath, Version`
    (chaîne `"0.46.4"` ou `""`), `Python` (chemin du `.venv`), `Supported` (bool, `Version >= 0.46.0` ; `$true`
    si version illisible).
  - `Compare-ComfyVersion([string]$A, [string]$B) -> int` (-1/0/1, comparaison numérique par composants).
  - `Get-DesktopModelDirs([string]$ConfigDir, $Install) -> string[]` : dossiers de base de modèles, dans
    l'ordre : `base_path` des sections du yaml de l'installation, `settings.json` `modelsDirs`,
    `<InstallPath>\ComfyUI\models` ; sans doublon, seulement ceux qui existent.
  - `Find-ExistingModel([string[]]$BaseDirs, [string]$RelPath, [long]$Size, [string]$Sha) -> hashtable`
    `@{ status = "found"|"homonym"|"absent"; path = <chemin trouvé ou ""> }` ; `$RelPath` du manifeste sans le
    préfixe `models\` (ex. `background_removal\birefnet_hr_matting.safetensors`). Nom+taille identiques → SHA
    calculé ; égal → found ; un fichier du même nom avec autre taille ou autre SHA → homonym.

- [ ] **Step 1: Write the failing tests** (`tests/test_desktop_ps.py`, harnais : un script PS qui dot-source
  `installer/desktop.ps1`, appelle la fonction et écrit `ConvertTo-Json -Depth 4` sur la sortie standard)
  - `test_detect_lists_valid_installs` : faux dossier config avec `installations.json` (2 entrées : une valide
    version `v0.46.4` dans `tmp\Comfy é\inst`, une avec `status: "installing"`) → 1 objet,
    `Version == "0.46.4"`, `Supported` vrai.
  - `test_detect_flags_old_versions` : `comfyVersion.baseTag = "v0.42.1"` → `Supported` faux.
  - `test_detect_ignores_broken_or_missing_installs` : fichier absent, `[]`, JSON invalide, `installPath`
    inexistant → liste vide, code de sortie 0.
  - `test_compare_versions` : `0.46.0` vs `0.46.4` → -1 ; `0.100.0` vs `0.46.4` → 1 ; `0.46` vs `0.46.0` → 0.
  - `test_model_dirs_from_yaml_settings_and_install` : yaml avec `base_path: '<tmp>\Shared é\models'`, settings
    `modelsDirs` = même dossier + un autre → 3 dossiers distincts dans l'ordre ci-dessus.
  - `test_find_existing_model_found_homonym_absent` : fichier identique dans le 2e dossier → found + chemin ;
    même nom autre contenu → homonym ; rien → absent.
- [ ] **Step 2: Run** `.venv\Scripts\python -m pytest tests/test_desktop_ps.py -v` — Expected: FAIL (script absent).
- [ ] **Step 3: Implement** `installer/desktop.ps1` (yaml : seules les lignes `base_path:` sont lues, valeur entre
  apostrophes ou non ; JSON via `ConvertFrom-Json` dans un `try`).
- [ ] **Step 4: Run** the tests — Expected: PASS.
- [ ] **Step 5: Commit** `git add installer/desktop.ps1 tests/test_desktop_ps.py && git commit -m "Installateur : détection de ComfyUI Desktop et recherche des modèles existants"`

### Task 2: Mode détection de bootstrap.ps1 et nouveaux paramètres

**Files:**
- Modify: `installer/bootstrap.ps1` (param, mode `-Detect`, arguments passés au moteur), `installer/craftbar.iss`
  (`[Files]` : embarquer `desktop.ps1` dans `{app}\setup`)
- Modify: `installer/build_manifest.py` (champ `min_comfyui: "0.46.0"`)
- Test: `tests/test_bootstrap.py`, `tests/test_manifest.py`

**Interfaces:**
- Consumes: `Get-DesktopInstalls`, `Get-DesktopModelDirs` (Task 1).
- Produces:
  - `bootstrap.ps1 -Detect <fichier> [-DesktopConfig <dir>]` : écrit (UTF-8 sans BOM) puis `exit 0`, sans
    manifeste ni réseau :
    ```
    count=<n>
    install=<id>|<name>|<installPath>|<version>|<1 ou 0 supported>
    models=<premier dossier de Get-DesktopModelDirs de la 1re installation>
    ```
    (une ligne `install=` par installation).
  - Nouveaux paramètres de `bootstrap.ps1` relayés tels quels à `engine.ps1` : `-ComfyMode` (`portable`
    défaut | `desktop`), `-DesktopId`, `-ModelsTo` (`desktop` défaut | `craftbar`), `-DesktopConfig`.
  - Manifeste : `"min_comfyui": "0.46.0"`.

- [ ] **Step 1: Write the failing tests** : `test_detect_mode_writes_installs` (faux config dir, 2 installs
  valides → `count=2`, deux lignes `install=`, `models=` = dossier du yaml) ; `test_detect_mode_without_desktop`
  → `count=0` ; `test_desktop_arguments_reach_the_engine` (moteur factice qui écrit ses arguments, comme les
  tests existants de bootstrap) → contient `-ComfyMode desktop -DesktopId inst-1 -ModelsTo craftbar` ;
  `test_manifest_has_min_comfyui` → `"0.46.0"`.
- [ ] **Step 2: Run** `.venv\Scripts\python -m pytest tests/test_bootstrap.py tests/test_manifest.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** (dot-source `desktop.ps1` depuis `$PSScriptRoot` dans les deux scripts).
- [ ] **Step 4: Run** — Expected: PASS ; puis la suite entière `.venv\Scripts\python -m pytest`.
- [ ] **Step 5: Commit** `"Installateur : détection de Desktop pour l'assistant, paramètres du mode Desktop"`

### Task 3: Le moteur en mode Desktop

**Files:**
- Modify: `installer/engine.ps1` (param ; plan des étapes ; `Install-FileComponent` ; nouvelle étape
  `desktop-config` ; textes `Get-Text`)
- Test: `tests/test_engine_steps.py`

**Interfaces:**
- Consumes: Task 1 (`Get-DesktopInstalls`, `Get-DesktopModelDirs`, `Find-ExistingModel`), Task 2 (paramètres).
- Produces (lus par la barre, Task 6) :
  - Bloc géré dans `<CodeDir>\config.toml`, remplacé entre `# --- installer: comfy ---` et
    `# --- end installer: comfy ---` (le reste du fichier est conservé) :
    ```toml
    [comfy]
    mode = "desktop"
    install_id = "<id>"
    extra_model_paths = "<CodeDir>/extra_model_paths.yaml"   # seulement si -ModelsTo craftbar
    [models]
    "birefnet_hr_matting.safetensors" = "craftbar/birefnet_hr_matting.safetensors"   # homonymes seulement
    ```
  - `<CodeDir>\extra_model_paths.yaml` (même contenu que `Get-ExtraModelPaths "<Root>\models"`) si
    `-ModelsTo craftbar`.
  - `<Root>\logs\desktop-files.txt` : une ligne par élément ajouté chez Desktop (`junction|<chemin>` puis
    `model|<chemin>` pour chaque modèle téléchargé dans un dossier de Desktop), sans doublon entre deux passes.

- [ ] **Step 1: Write the failing tests** (installation Desktop factice sous `tmp\Comfy é`, faux config dir,
  `-DesktopConfig`, serveur HTTP local des tests existants pour les fichiers) :
  - `test_desktop_mode_skips_comfyui_and_links_the_nodes` : items `comfyui` et `comfyui-config` → `skipped`,
    item `desktop-config` → `done` ; `<install>\ComfyUI\custom_nodes\craftbar_nodes` est une jonction vers
    `<CodeDir>\comfy_nodes\craftbar_nodes` ; `config.toml` contient `mode = "desktop"` et l'id.
  - `test_desktop_models_found_are_not_downloaded` : le fichier du manifeste déjà présent (même contenu) dans le
    dossier partagé → aucun téléchargement (le serveur de test compte les requêtes : 0), item `done`.
  - `test_desktop_models_go_to_the_chosen_place` : `-ModelsTo desktop` → téléchargé sous
    `<modelsDirs[0]>\<type>\` et listé dans `desktop-files.txt` ; `-ModelsTo craftbar` → sous `<Root>\models\…`,
    `extra_model_paths.yaml` écrit dans `<CodeDir>`, rien dans `desktop-files.txt` hormis la jonction.
  - `test_desktop_homonym_goes_to_a_craftbar_subfolder` : même nom, autre contenu → fichier de l'utilisateur
    intact, le nôtre dans `<type>\craftbar\`, ligne `[models]` dans `config.toml`.
  - `test_desktop_too_old_is_refused` : version `0.42.1` → état `error`, message contenant `0.46.0`.
  - `test_desktop_rerun_changes_nothing` : deux passes → même `config.toml` (un seul bloc), même
    `desktop-files.txt`, 0 téléchargement à la 2e.
- [ ] **Step 2: Run** `.venv\Scripts\python -m pytest tests/test_engine_steps.py -k desktop -v` — Expected: FAIL.
- [ ] **Step 3: Implement** : en mode `desktop`, l'installation est choisie par `-DesktopId` (absente → erreur
  « ComfyUI Desktop introuvable ») ; version refusée avant toute étape ; le composant `7z` `comfyui` et
  `comfyui-config` passent `skipped` et la pseudo-étape `desktop-config` (kind `desktop-config`, après le code
  et `env`) est ajoutée ; les fichiers `models\…` passent par `Find-ExistingModel` avant `Save-Download`.
  Jonction existante vers la même cible → laissée ; vers une autre cible → remplacée (`[IO.Directory]::Delete`
  sans récursion).
- [ ] **Step 4: Run** — Expected: PASS ; puis `tests/test_engine.py tests/test_engine_steps.py` en entier.
- [ ] **Step 5: Commit** `"Moteur : installation sur ComfyUI Desktop (nœuds, modèles existants, emplacement choisi)"`

### Task 4: Page de l'assistant et désinstallation

**Files:**
- Modify: `installer/craftbar.iss` (page, `EngineParams`, désinstallation), `installer/lang/fr.isl`,
  `installer/lang/en.isl`

**Interfaces:**
- Consumes: `bootstrap.ps1 -Detect` (Task 2), paramètres moteur (Task 2), `desktop-files.txt` (Task 3).

- [ ] **Step 1: Implement the page** (`CreateCustomPage` après `wpSelectDir`, ignorée si `count=0` ou en mode
  `/UPDATE` — une mise à jour garde le choix initial, relu dans `{app}\CraftBar\config.toml` : `mode =
  "desktop"` → mêmes paramètres) : détection en lançant `bootstrap.ps1 -Detect {tmp}\desktop.txt` (caché,
  `ewWaitUntilTerminated`) à l'arrivée sur la page ; choix « Utiliser ComfyUI Desktop » (une installation par
  bouton si plusieurs, libellé `nom — dossier — version`) / « Installer un ComfyUI séparé pour CraftBar » ;
  choix des modèles « Avec les modèles de ComfyUI Desktop (<models>) » (défaut) / « Dans le dossier de CraftBar ».
  Installation non supportée : son bouton est désactivé avec « ComfyUI <version> : mettez-le à jour dans Comfy
  Desktop (0.46 minimum) ». `EngineParams` ajoute `-ComfyMode desktop -DesktopId <id> -ModelsTo <choix>`.
  L'espace disque demandé (`CreateDirFreeLabel`) retire ComfyUI (2 Go) en mode Desktop.
- [ ] **Step 2: Implement uninstall** : avant la suppression des dossiers, lire `{app}\logs\desktop-files.txt` ;
  `junction|…` → `RemoveDir` (supprime le lien sans suivre la cible) ; `model|…` → `DeleteFile`. Rien d'autre.
- [ ] **Step 3: Compile** `installer\fetch_tools.ps1` puis `ISCC installer\craftbar.iss /DMyVersion=0.2.0 /Odist`
  — Expected: `ISCC exit 0`, aucun avertissement nouveau.
- [ ] **Step 4: Run** la suite entière — Expected: PASS.
- [ ] **Step 5: Commit** `"Assistant : page « ComfyUI déjà installé », désinstallation propre chez Desktop"`

### Task 5: Lecture des réglages de Desktop côté barre

**Files:**
- Create: `craftbar/desktop.py`
- Test: `tests/test_desktop.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class DesktopInstall: id: str; name: str; install_path: Path; version: str;
    python: Path`
  - `DEFAULT_CONFIG_DIR: Path` (`%APPDATA%\Comfy Desktop`)
  - `load_install(install_id: str, config_dir: Path = DEFAULT_CONFIG_DIR) -> DesktopInstall | None`
  - `server_command(inst: DesktopInstall, port: int, extra_yaml: Path | None = None,
    config_dir: Path = DEFAULT_CONFIG_DIR) -> tuple[list[str], Path]` (commande des contraintes globales, cwd)
  - `running_server_port(inst: DesktopInstall, processes: Iterable[tuple[int, str]]) -> int | None` :
    processus dont la ligne de commande contient `main.py` et `<install_path>` (insensible à la casse) ;
    port de `--port N`, 8188 si absent.
  - `version_ok(version: str, minimum: str = "0.46.0") -> bool`
  - `python_processes() -> list[tuple[int, str]]` (PID, ligne de commande des `python*.exe`, via
    `Get-CimInstance` dans un `powershell -NoProfile` sans fenêtre ; liste vide en cas d'échec)

- [ ] **Step 1: Write the failing tests** : `test_load_install_reads_path_version_and_python` ;
  `test_load_install_unknown_or_broken_returns_none` ; `test_server_command_matches_desktop` (ordre exact des
  arguments, avec et sans `extra_yaml`, cwd = `install_path`, pas de `--enable-manager`) ;
  `test_running_server_port_reads_the_port_of_that_install_only` (deux lignes : une autre installation port 8000,
  la nôtre `--port 8189` → 8189 ; la nôtre sans `--port` → 8188 ; aucune → None) ; `test_version_ok`.
- [ ] **Step 2: Run** `.venv\Scripts\python -m pytest tests/test_desktop.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** `craftbar/desktop.py`.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `"Barre : lecture des réglages de ComfyUI Desktop"`

### Task 6: Réglage de la barre et noms de modèles

**Files:**
- Modify: `craftbar/config.py`, `craftbar/workflows.py`
- Test: `tests/test_config.py` (créer s'il n'existe pas), `tests/test_workflows.py`

**Interfaces:**
- Consumes: le bloc `config.toml` de Task 3.
- Produces:
  - `@dataclass(frozen=True) class ComfySettings: mode: str = "portable"; install_id: str = "";
    extra_model_paths: Path | None = None; model_names: dict[str, str] = {}` (via `field(default_factory=dict)`)
  - `load_comfy(repo: Path = REPO) -> ComfySettings` et la constante `COMFY = load_comfy()`.
  - `workflows.build(name, model_names: dict[str, str] | None = None, **values)` : toute entrée chaîne égale
    à une clé de `model_names` est remplacée par sa valeur ; par défaut `config.COMFY.model_names`.

- [ ] **Step 1: Write the failing tests** : `test_comfy_settings_default_portable` (pas de config.toml) ;
  `test_comfy_settings_desktop_block` (le bloc exact de Task 3 → champs lus) ;
  `test_build_maps_model_names` (`{"birefnet_hr_matting.safetensors": "craftbar/birefnet_hr_matting.safetensors"}`
  → le nœud `LoadBackgroundRemovalModel` de `matte_hr` reçoit le nom mappé ; sans mapping, inchangé).
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** la suite entière — Expected: PASS.
- [ ] **Step 5: Commit** `"Barre : réglage du mode Desktop et noms de modèles"`

### Task 7: ComfyClient en mode Desktop (lancement caché, serveur de Desktop, bascule)

**Files:**
- Modify: `craftbar/comfy.py`, `craftbar/app.py` (`Api.cancel`, boucle de bascule), `craftbar/tray.py`
- Test: `tests/test_comfy.py`, `tests/test_app.py`, `tests/test_tray.py`

**Interfaces:**
- Consumes: Task 5 (`load_install`, `server_command`, `running_server_port`, `python_processes`,
  `version_ok`), Task 6 (`COMFY`).
- Produces:
  - `ComfyClient(url=..., autostart=True, settings: ComfySettings = COMFY, processes=python_processes)` ;
    attribut `owned: bool` (vrai quand la barre a lancé le serveur courant) ; `self.url` peut changer de port.
  - `ensure_running()` : mode desktop → si `running_server_port` trouve Desktop, `url` = ce port,
    `owned = False`, rien lancé ; sinon lance `server_command(..., port=8188, extra_yaml=settings.extra_model_paths)`
    caché, `owned = True`. Installation introuvable → `ComfyUnavailable("ComfyUI Desktop introuvable : …")`.
  - `stop()` : ne fait rien si `owned` est faux.
  - `restart()` : `owned` faux → `ComfyError("ComfyUI Desktop est ouvert : redémarrez-le depuis Comfy Desktop")`.
  - `check_compat() -> str | None` : message si `/system_stats` donne une version refusée (« Mettez ComfyUI à
    jour dans Comfy Desktop (0.46 minimum) ») ou si `/object_info/CraftBar_RemoveBackgroundHR` est vide
    (« Relancez ComfyUI pour charger les nœuds de CraftBar ») ; appelé une fois après le premier
    `ensure_running` réussi, le message s'affiche dans la barre.
  - `adopt_desktop_if_open() -> bool` : mode desktop, `owned` vrai, Desktop a démarré son propre serveur
    (port ≠ le nôtre) → arrête le nôtre, `url` = celui de Desktop, `owned = False`, renvoie vrai.
  - `App` : un fil appelle `adopt_desktop_if_open()` toutes les 15 s quand `COMFY.mode == "desktop"` et que la
    barre n'est pas occupée. `Api.cancel` : filet de sécurité seulement si `comfy.owned`, sinon message
    « ComfyUI Desktop ne répond pas : redémarrez-le depuis Comfy Desktop ».

- [ ] **Step 1: Write the failing tests** (faux processus et faux `server_command` injectés ; aucun vrai
  lancement) : `test_desktop_open_is_used_without_launching` (processus Desktop port 8189 → url `:8189`,
  `owned` faux, `Popen` jamais appelé) ; `test_desktop_closed_is_launched_hidden` (Popen reçu avec la commande
  de `server_command`, `CREATE_NO_WINDOW`, `owned` vrai) ; `test_stop_and_restart_never_touch_desktop`
  (`owned` faux → `kill` jamais appelé, `restart` lève le message) ; `test_adopt_switches_to_desktop`
  (nôtre 8188 + Desktop 8189 → `kill` du nôtre seul, url `:8189`) ; `test_check_compat_messages` (faux serveur :
  version 0.42.1 → message de mise à jour ; nœud absent → message de relance ; OK → None) ;
  `test_cancel_on_desktop_server_only_warns` (`owned` faux, travail bloqué → aucun `restart`, message affiché).
- [ ] **Step 2: Run** `.venv\Scripts\python -m pytest tests/test_comfy.py tests/test_app.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.** Le mode portable garde exactement le comportement actuel (tests existants inchangés).
- [ ] **Step 4: Run** la suite entière — Expected: PASS.
- [ ] **Step 5: Commit** `"Barre : ComfyUI Desktop lancé caché, utilisé s'il est ouvert, jamais arrêté par la barre"`

### Task 8: Vérification réelle sur ce PC (Desktop `E:\comfy\ComfyUI`)

Ne modifie que des éléments ajoutés pour le test ; tout est retiré à la fin. Accord de l'utilisateur à demander
avant de commencer (la barre est relancée, un lien est ajouté dans `E:\comfy\ComfyUI\ComfyUI\custom_nodes`).

- [ ] **Step 1: Moteur réel, sans modèles** : `bootstrap.ps1` (via le moteur local) avec `-Root
  H:\AI\cbtest -ComfyMode desktop -DesktopId <id réel> -ModelsTo craftbar -NoModels` — Expected : jonction
  créée, `config.toml` du dossier de test avec le bloc, `comfyui` sauté, aucun fichier modifié dans
  `%APPDATA%\Comfy Desktop` (horodatages relevés avant/après).
- [ ] **Step 2: Barre réelle** : dans `H:\AI\Assistant\config.toml`, bloc Desktop avec `extra_model_paths` vers
  un yaml de test pointant sur `H:\AI\models` ; jonction `craftbar_nodes` vers `H:\AI\Assistant`. Desktop fermé,
  arrêter le ComfyUI portable, relancer la barre (`H:\AI\CraftBar.lnk`) — Expected : un serveur caché sur 8188
  depuis `E:\comfy\ComfyUI`, aucune fenêtre ; détourage et une génération réussis.
- [ ] **Step 3: Bascule** : l'utilisateur ouvre Comfy Desktop — Expected : en moins de 30 s, le serveur caché
  s'arrête, la barre utilise celui de Desktop ; un détourage réussit ; « Relancer ComfyUI » affiche le message
  sans toucher Desktop.
- [ ] **Step 4: Remise en état** : retirer le bloc de `config.toml`, la jonction de test et `H:\AI\cbtest`
  (dont sa jonction, avec `RemoveDir`) ; relancer la barre en mode portable ; vérifier qu'elle détoure.
- [ ] **Step 5: Commit** des éventuelles corrections, puis notes de version (0.2.0) dans `CHANGELOG.md`.
