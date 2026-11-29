# Installateur CraftBar et mises à jour — conception

Date : 2026-11-29. Statut : validé (installateur web, dépôt public).

## Intention

CraftBar va être partagé sur GitHub avec des utilisateurs qui ne sont pas forcément techniques. Aujourd'hui,
l'installer demande de cloner un dépôt et de lancer un script PowerShell. Le but : **un installateur Windows
classique à double-cliquer**, téléchargé depuis la page « Releases » du dépôt, qui montre clairement où en est
chaque étape (surtout les ~19 Go de modèles), et **des mises à jour simples** quand une correction ou une nouvelle
fonction sort.

## Objectifs

- Un installateur **web** `CraftBar-Setup.exe`, toujours au même lien
  (`https://github.com/lampshaaade/craftbar/releases/latest/download/CraftBar-Setup.exe`) : il ne contient pas le
  code de CraftBar, il va chercher la dernière version publiée sur GitHub au moment où on le lance. Il n'est
  pas nécessaire de le retélécharger entre deux versions.
- L'assistant Windows habituel (accueil, licences, dossier, installation, fin), en français ou en anglais selon
  la langue de Windows.
- Choix du dossier d'installation ; par défaut, le disque qui a le plus d'espace libre, hors C: s'il existe un
  autre disque avec assez de place.
- **Tout est téléchargé directement dans le dossier choisi** : rien ne transite par C: (ni modèles, ni archives,
  ni Python, ni cache de paquets), hors les quelques Mo de fichiers temporaires d'Inno Setup lui-même.
- Une page d'installation détaillée : une ligne par étape avec son état, une barre pour le fichier en cours
  (pourcentage, vitesse, temps restant) et une barre globale.
- Reprise : si la connexion coupe, ou si l'utilisateur annule, relancer l'installateur reprend là où il s'était
  arrêté, sans retélécharger ce qui est fini.
- Chaque fichier téléchargé est vérifié (taille et SHA-256).
- Mises à jour : la barre signale une nouvelle version ; un clic télécharge et lance l'installateur de cette
  version, qui ne télécharge que ce qui a changé et relance CraftBar.
- Désinstallation propre depuis « Applications installées » de Windows.

## Non-objectifs

- Signature de code : sans certificat, Windows affiche l'avertissement SmartScreen au premier lancement ; le
  README explique comment passer outre (« Informations complémentaires » puis « Exécuter quand même »).
- Autres systèmes (macOS, Linux) et cartes graphiques AMD ou Intel.
- Inclure les modèles dans l'installateur (limite GitHub de 2 Go par fichier ; ils sont téléchargés).
- Mises à jour silencieuses et forcées.

## Anti-objectifs

- Remplir le disque C: d'un utilisateur qui a choisi un autre disque.
- Une installation qui casse à mi-chemin et oblige à tout recommencer.
- Demander des droits administrateur sans nécessité.

## Contraintes

- Windows 10 (1803+) ou 11, PowerShell 5.1 (toujours présent), carte NVIDIA, environ 30 Go libres.
- Les composants externes gardent leurs versions testées : ComfyUI 0.46.0, PhotoCraft 0.23.1, modèles listés
  avec leur empreinte (voir `install.ps1`).
- Les licences des modèles (dont qwen-research pour Qwen-Image 2.1) doivent être présentées avant le
  téléchargement.

## Approches envisagées

1. **Inno Setup avec sa page de téléchargement intégrée.** Familier, mais il télécharge dans le dossier
   temporaire de Windows (sur C:) sans reprise possible : contraire à l'objectif « rien sur C: » et fragile sur
   des fichiers de 9 Go.
2. **Petit installateur, puis une fenêtre d'installation au style de la barre (pywebview).** Bonne progression
   et mises à jour intégrées à la barre, mais l'expérience sort de l'assistant Windows habituel.
3. **Exécutable unique en Python ou PowerShell compilé.** Écarté : fausses alertes antivirus fréquentes, lourd.

**Choix de l'utilisateur : l'approche 1 (l'assistant Windows classique), avec téléchargement direct dans le
dossier choisi, en installateur web** (il récupère la dernière version publiée au lieu de l'embarquer). Pour tenir cette contrainte, la page d'installation de l'assistant n'utilise pas le
téléchargeur d'Inno Setup : elle pilote un moteur d'installation inclus dans l'installateur et affiche sa
progression.

## Conception

### Disposition sur le disque

Dossier choisi `<D>` (par défaut `X:\CraftBar`, X = disque le plus libre) :

```
<D>\CraftBar\          code de la barre (+ .venv)
<D>\ComfyUI\           ComfyUI portable
<D>\PhotoCraft\        PhotoCraft portable
<D>\models\            modèles
<D>\downloads\         archives en cours (.part) ; supprimées une fois extraites
<D>\photocraft-bridge\, outputs\, logs\
<D>\.uv\               Python et cache de paquets (UV_PYTHON_INSTALL_DIR, UV_CACHE_DIR)
```

C'est la disposition déjà gérée par `craftbar/config.py` (racine = dossier parent du code) : aucun
`config.toml` n'est nécessaire.

### L'installateur (Inno Setup 6)

- `installer/craftbar.iss`, construit en `CraftBar-Setup.exe` (environ 30 Mo : l'assistant, `uv.exe`, `7zr.exe`
  et un moteur de secours). Il ne contient pas le code de la barre.
- Au lancement, il lit la dernière release via l'API GitHub (`/repos/lampshaaade/craftbar/releases/latest`) et
  télécharge son `components.json` (manifeste de la version) et son `engine.ps1` (moteur de cette version) ;
  sans réseau, il le dit clairement et s'arrête.
- Le code de CraftBar est un composant comme les autres : l'archive `craftbar-<version>.zip` de la release, avec
  son empreinte dans le manifeste.
- Installation par utilisateur, sans droits administrateur (`PrivilegesRequired=lowest`), `AppId` fixe pour
  que les versions suivantes soient reconnues comme des mises à jour.
- Pages :
  1. Accueil (avertissement : carte NVIDIA de 10 Go, ~30 Go, connexion internet).
  2. Licences : la licence MIT de CraftBar, puis une page d'information sur les licences des composants et
     modèles (PhotoCraft, ComfyUI GPL-3.0, Qwen-Image qwen-research, SAM, BiRefNet, LaMa, ViTMatte), à accepter.
  3. Dossier d'installation, avec l'espace libre affiché et un refus clair s'il manque de la place.
  4. Options : raccourci sur le bureau (coché) ; « Affinage des cheveux (ViTMatte, 0,4 Go) » (coché).
  5. **Page « Téléchargement et installation des composants »** (page personnalisée, décrite ci-dessous).
  6. Fin : « Lancer CraftBar » (coché).
- Vérifications avant de commencer : carte NVIDIA présente (`nvidia-smi`), mémoire vidéo et vive (avertissement
  sous 10 Go / 32 Go, sans bloquer), espace disque (bloquant).

### Le moteur d'installation

- Un script PowerShell (`installer/engine.ps1`), tiré de l'actuel `install.ps1`, et un manifeste
  `installer/components.json` (versions, adresses, tailles, empreintes) : une seule liste pour l'installateur, les
  mises à jour et le script en ligne de commande.
- Étapes : code de CraftBar (archive de la release, extraite dans `<D>\CraftBar`, en gardant `.venv`,
  `config.toml` et les réglages), environnement Python de la barre (uv), ComfyUI (téléchargement, extraction 7-Zip,
  `extra_model_paths.yaml`, lien des nœuds CraftBar), PhotoCraft (téléchargement, extraction), modèles un par un.
- Téléchargement en PowerShell (requêtes HTTP par blocs avec reprise par en-tête `Range`), écrit directement dans
  `<D>`, puis taille et SHA-256 vérifiées.
- Progression écrite dans un petit fichier JSON (`<D>\logs\install-progress.json`) : étape en cours, liste des
  étapes et leur état, octets reçus et total du fichier, vitesse, octets totaux.
- Journal détaillé dans `<D>\logs\install.log`, affiché en cas d'erreur.
- Lancé caché par l'installateur ; la page lit le fichier de progression toutes les 300 ms et met à jour ses
  barres et sa liste ; « Annuler » arrête le moteur proprement (les fichiers partiels restent pour la reprise).
- En cas d'erreur : message clair (réseau, espace disque, empreinte incorrecte), bouton « Réessayer » qui relance
  le moteur, qui reprend.

Maquette de la page :

```
 Téléchargement et installation des composants
 ─────────────────────────────────────────────
  ✓ Environnement de CraftBar
  ✓ ComfyUI 0.46.0
  ✓ PhotoCraft 0.23.1
  ▶ Modèle Qwen-Image 2.1 (texte)            4,1 / 9,4 Go
    [██████████░░░░░░░░░░░░]  44 %   38 Mo/s   2 min 20 s
  · Modèle SAM 3.1
  · Modèle LaMa
  ─────────────────────────────────────────────
  Total  [████████░░░░░░░░░░░░░░]  9,6 / 21,8 Go
                                          [ Annuler ]
```

### Mises à jour

- `craftbar/__init__.py` porte la version (`__version__`) ; le manifeste de chaque release la répète.
- L'installateur se copie dans `<D>\CraftBar-Setup.exe` : c'est lui qui fait les mises à jour.
- Au démarrage, puis une fois par jour, la barre interroge l'API GitHub
  (`/repos/lampshaaade/craftbar/releases/latest`), sans bloquer ni rien envoyer d'autre que la requête.
- Si une version plus récente existe : un point bleu sur le bouton ⋯ et, dans le menu,
  « Mise à jour vers <version> disponible » (avec le titre de la release).
- Un clic : CraftBar lance `<D>\CraftBar-Setup.exe` en mode mise à jour (rien à retélécharger pour
  l'installateur lui-même) (dossier déjà connu, pages réduites à la progression) ; CraftBar se ferme ;
  le moteur ne télécharge que ce qui manque ou a changé dans le manifeste ; CraftBar est relancé à la fin.
- Les réglages (`craftbar_settings.json`, `config.toml`) et les modèles déjà présents sont conservés.

### Désinstallation

- Supprime le code, ComfyUI, PhotoCraft, l'environnement Python et les raccourcis.
- Demande s'il faut aussi supprimer les modèles (19 Go) et le dossier `outputs` ; par défaut, oui pour les
  modèles, non pour `outputs` (images de l'utilisateur).

### Publication

- Une action GitHub (`.github/workflows/release.yml`), sur chaque étiquette `v*` : lance les tests unitaires,
  construit `craftbar-<version>.zip` (le code), `components.json` (avec l'empreinte de ce zip) et `engine.ps1`,
  construit `CraftBar-Setup.exe` avec Inno Setup, et attache les quatre fichiers à la release. Publier une
  correction revient à créer une étiquette ; l'installateur n'a à changer que si son assistant change.
- `install.ps1` reste disponible pour une installation en ligne de commande et s'appuie sur le même manifeste.

## Décisions prises en relisant (à vérifier)

- **Un seul disque (C:)** : le dossier par défaut est alors `C:\CraftBar` ; l'objectif « rien sur C: » vise le
  cas où l'utilisateur choisit un autre disque.
- **Fichiers en cours d'utilisation pendant une mise à jour** : l'installateur ferme lui-même la barre et
  ComfyUI. PhotoCraft n'est fermé que si sa version change, et seulement après avoir demandé à l'utilisateur
  d'enregistrer son travail (bouton « Réessayer » tant qu'il est ouvert).
- **Installation de développement** (dépôt cloné, comme `H:\AI\Assistant`) : la barre ne propose pas de mise à
  jour quand elle tourne depuis un dossier `.git` ; on y met à jour avec git.
- **Numéros de version** : `vMAJEUR.MINEUR.CORRECTIF`, première release publique `v0.1.0`.
- **Dépôt public** (confirmé) : nécessaire pour que l'installateur et les mises à jour soient téléchargeables
  sans compte GitHub.
- **Compatibilité installateur / moteur** : le manifeste indique la version minimale de l'installateur ; si
  celui de l'utilisateur est trop ancien, il le dit et donne le lien du nouveau.


## Révision 2026-11-29 : alerte antivirus

Windows Defender a classé le premier `CraftBar-Setup.exe` construit en `Trojan:Win32/Bearfoos.A!ml` (heuristique
d'apprentissage automatique) : installateur non signé, PowerShell lancé caché avec contournement de stratégie, et
surtout **un script téléchargé puis exécuté** (schéma d'un « téléchargeur » malveillant). Décision de
l'utilisateur (option 1) :

- **L'installateur ne télécharge plus aucun script à exécuter.** Le moteur (`engine.ps1`) est inclus dans
  l'installateur ; seules des données sont téléchargées : `components.json` (manifeste de la dernière release), le
  code de CraftBar (zip), ComfyUI, PhotoCraft, les modèles. `engine.ps1` n'est plus un fichier de release.
- **Mises à jour** : quand le manifeste de la dernière release demande un installateur plus récent
  (`min_installer`) — ce qui sera le cas à chaque changement du moteur —, l'installateur le dit et donne le lien.
  Depuis la barre, « Mise à jour disponible » télécharge le `CraftBar-Setup.exe` de la dernière release dans
  `<D>\downloads` (avec progression) puis le lance en mode mise à jour ; l'utilisateur n'a toujours rien à
  télécharger lui-même.
- **Contrôle avant publication** : chaque installateur construit est analysé par Windows Defender
  (`MpCmdRun.exe -Scan -ScanType 3 -File …`) ; une détection bloque la publication. Chaque release est aussi soumise
  à Microsoft comme faux positif (https://www.microsoft.com/wdsi/filesubmission). La signature de code reste une
  option pour plus tard.

## Laissé au constructeur

- Le détail de l'interface Pascal Script d'Inno (minuterie de lecture de la progression, mise en page exacte).
- Le découpage du moteur en fonctions, le format exact du fichier de progression.
- Les textes exacts en français et en anglais.
