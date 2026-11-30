# CraftBar sur un ComfyUI Desktop déjà installé — design

## Pourquoi

Un utilisateur qui a déjà ComfyUI Desktop ne veut pas d'un second ComfyUI sur son PC (le portable 0.46.0 que
l'installateur pose aujourd'hui dans `<D>\ComfyUI`). CraftBar doit se brancher sur son ComfyUI Desktop : un seul
ComfyUI. Il doit aussi pouvoir choisir où vont les modèles de CraftBar : avec les siens, ou dans le dossier de
CraftBar.

## Objectifs

- L'installateur détecte ComfyUI Desktop et, s'il est là, n'installe pas le ComfyUI portable.
- Il vérifie la version de ComfyUI ; trop ancienne pour CraftBar, il le dit et explique comment la mettre à jour
  dans Desktop (CraftBar ne met jamais Desktop à jour).
- Les modèles de CraftBar vont dans **le dossier de modèles de Desktop** (partagés avec ses workflows) ; un
  modèle déjà présent n'est pas retéléchargé. *(Révisé le 30/11 après le test réel : l'option « dans le dossier
  de CraftBar » a été retirée, le serveur de Desktop ouvert par l'utilisateur ne voyant que ses propres dossiers
  de modèles, ce qui cassait la bascule.)*
- Les nœuds de CraftBar sont ajoutés aux `custom_nodes` de l'installation Desktop.
- La barre démarre ce ComfyUI **caché**, comme le portable aujourd'hui ; si Desktop est déjà ouvert, elle utilise
  son serveur.

## Non-objectifs

- Les ComfyUI portable ou installés à la main déjà présents (plus tard si besoin).
- Mettre à jour ComfyUI ou Desktop.
- Faire voir les modèles rangés dans `<D>\models` à l'application Desktop elle-même (ses workflows) : il
  faudrait modifier ses réglages.

## Anti-objectifs (échec même si « ça marche »)

- Casser Desktop ou les workflows de l'utilisateur : rien n'est installé dans son environnement Python, aucun
  fichier de Desktop n'est modifié ; seul un lien `custom_nodes\craftbar_nodes` est ajouté (retiré à la
  désinstallation), plus, s'il l'a choisi, des modèles dans ses dossiers de modèles.
- Retélécharger des modèles qu'il a déjà.
- Fermer ou relancer un ComfyUI que l'utilisateur a ouvert lui-même dans Desktop.
- Deux ComfyUI chargés en même temps (la mémoire vidéo ne suffit pas).

## Ce que montre une installation réelle (Comfy Desktop 1.2.2, relevé le 30/11/2026)

- Desktop gère **plusieurs installations** de ComfyUI, listées dans `%APPDATA%\Comfy Desktop\installations.json`
  : `id`, `installPath` (ex. `E:\comfy\ComfyUI`), `comfyVersionTag` / `comfyVersion.baseTag` (ex. `v0.46.4`),
  `launchArgs`, `launchMode` (`window`, `external`, `console`), `status`.
- Réglages communs : `%APPDATA%\Comfy Desktop\settings.json` (`modelsDirs`, `inputDir`, `outputDir`,
  `installDir`). Dossier de modèles partagé par défaut : `%LOCALAPPDATA%\Comfy-Desktop\ComfyUI-Shared\models`.
- Chemins de modèles de chaque installation : `%APPDATA%\Comfy Desktop\instance-model-paths\<id>.yaml`
  (généré par Desktop, « ne pas modifier »). Chaque installation voit aussi son propre `ComfyUI\models`.
- `custom_nodes` est propre à l'installation : `<installPath>\ComfyUI\custom_nodes`.
- Lancement par Desktop (répertoire de travail `<installPath>`) :
  `<installPath>\ComfyUI\.venv\Scripts\python.exe -s ComfyUI\main.py --enable-manager --enable-assets
  --extra-model-paths-config <instance-model-paths\<id>.yaml> --input-directory <inputDir> --output-directory
  <outputDir> --port <port>` (8189 ici, 8188 étant pris ; Desktop prend un port libre).
- ComfyUI se met à jour seul dans Desktop (`autoUpdateComfyUI`) : environnement 0.42.1, ComfyUI 0.46.4.
- Python 3.13 ; `transformers>=4.50.3` fait partie des dépendances de base : les nœuds de CraftBar n'ont besoin
  de rien d'autre. Tout ce que la barre utilise d'autre est dans le cœur de ComfyUI ≥ 0.46.

## Approches

- **A. Brancher CraftBar entièrement sur Desktop** — choisie. Un seul ComfyUI.
- B. Garder le ComfyUI de CraftBar et partager seulement les modèles : écartée, il resterait deux ComfyUI.
- C. A généralisé à tout ComfyUI existant : reportée.
- Démarrage : **lancement caché de la commande de Desktop par la barre** — choisi (pas de fenêtre, comme le
  portable). Écartés : ouvrir l'application Desktop (sa fenêtre s'ouvre) ; son mode « Console only » (dépend de
  l'application). Risque accepté : la commande peut changer avec une version de Desktop ; elle est relue dans ses
  réglages à chaque lancement.

## Design

### Installation (assistant et moteur)

1. **Détection** : `installations.json` existe et contient au moins une installation `status: installed` dont
   `<installPath>\ComfyUI\main.py` et le Python de `.venv` existent. Plusieurs → l'assistant propose la liste
   (nom, dossier, version) ; une seule → elle est proposée directement. Aucune → installation actuelle inchangée.
2. **Page de l'assistant « ComfyUI déjà installé »** :
   - « Utiliser ComfyUI Desktop (<nom>, <dossier>, version <x>) » — coché par défaut — ou « Installer un ComfyUI
     séparé pour CraftBar » (comportement actuel).
   - Si Desktop est utilisé : « Où ranger les modèles de CraftBar (environ 20 Go) ? » —
     **Avec les modèles de ComfyUI Desktop** (`<modelsDirs[0]>`, visibles aussi dans ses workflows ; par défaut)
     ou **Dans le dossier de CraftBar** (`<D>\models`, séparé de Desktop, supprimé avec CraftBar).
3. **Version** : `comfyVersion.baseTag` (sinon `comfyVersionTag`) < `min_comfyui` (0.46.0 dans
   `components.json`) → page bloquante « Mettez ComfyUI à jour dans Comfy Desktop, puis relancez l'installation ».
   Illisible → avertissement non bloquant ; la barre vérifiera au lancement.
4. **Composant `comfyui`** : sauté (« ComfyUI Desktop »).
5. **Modèles** : chaque modèle est cherché, par **nom et taille** puis SHA-256, dans tous les dossiers de modèles
   que voit l'installation (`instance-model-paths\<id>.yaml`, `settings.json` `modelsDirs`,
   `<installPath>\ComfyUI\models`) et dans `<D>\models`. Trouvé identique → utilisé sur place. Absent →
   téléchargé à l'emplacement choisi (`<dossier>\<type>\<fichier>`). Même nom, contenu différent → téléchargé
   dans `<dossier>\<type>\craftbar\` sans toucher au sien ; son nom relatif est noté dans `config.toml`
   (`[models]`) et les workflows de la barre prennent leurs noms de modèles de là. LaMa et ViTMatte se trouvent
   dans `models\inpaint` et `models\vitmatte` à côté de `background_removal` ou du dossier `models` : rien de
   plus à faire.
6. **Nœuds** : jonction `<installPath>\ComfyUI\custom_nodes\craftbar_nodes` →
   `<D>\CraftBar\comfy_nodes\craftbar_nodes`.
7. **Réglage de la barre** (`config.toml`) : `[comfy] mode = "desktop"`, `install_id = "<id>"` ; si les modèles
   vont dans `<D>\models`, le `extra_model_paths.yaml` de CraftBar est écrit dans `<D>\CraftBar\` (pas chez
   Desktop) pour le lancement caché.
8. **Désinstallation** : retire la jonction et les modèles que CraftBar a téléchargés (liste tenue par le
   moteur) ; rien d'autre chez Desktop.

### Utilisation (la barre)

1. **Lancement caché** : à chaque démarrage, la barre relit `installations.json` (installation `install_id`),
   `settings.json` et le yaml de l'installation, et lance sans fenêtre
   `<.venv>\Scripts\python.exe -s ComfyUI\main.py --extra-model-paths-config <yaml de Desktop>
   [--extra-model-paths-config <yaml de CraftBar>] --input-directory <inputDir> --output-directory <outputDir>
   --port 8188` (répertoire de travail `<installPath>`), sans `--enable-manager` (inutile à la barre).
   Journal dans `<D>\logs\comfyui.log`.
2. **Desktop déjà ouvert** : avant de lancer, la barre cherche un serveur de cette installation (processus dont le
   chemin est `<installPath>`, port lu dans sa ligne de commande) et l'utilise sans rien lancer.
3. **Desktop ouvert pendant que la barre tourne** : Desktop démarrerait un second ComfyUI. La barre surveille
   (toutes les quelques secondes) l'apparition d'un serveur de cette installation qu'elle n'a pas lancé ; dès
   qu'il répond, elle arrête son serveur caché (hors calcul en cours) et bascule sur celui de Desktop.
4. **Vérifications au premier contact** : version ≥ minimale et nœuds `CraftBar_*` présents (`/object_info`),
   sinon message clair (« Mettez ComfyUI à jour dans Comfy Desktop » / « Relancez ComfyUI Desktop pour charger
   les nœuds de CraftBar »).
5. **Relances** : « Relancer ComfyUI » (icône) et le filet de sécurité d'« Annuler » n'agissent que sur le
   serveur caché lancé par la barre. Si c'est celui de Desktop : interruption normale et par couche seulement,
   puis « ComfyUI Desktop ne répond pas : redémarrez-le depuis Comfy Desktop ». « Tout quitter » n'arrête que ce
   que la barre a lancé.
6. **Mémoire vidéo** : inchangé (`/free` avant un détourage, nœud adaptatif).

## Laissé au constructeur

- Les textes exacts (français/anglais) des pages et messages.
- Le format de la liste des modèles téléchargés pour la désinstallation.
- Le délai de surveillance de l'ouverture de Desktop.

## Vérification

ComfyUI Desktop 1.2.2 est installé sur la machine de développement (installation `E:\comfy\ComfyUI`). À tester
de bout en bout : lancement caché (Desktop fermé), détection, modèles trouvés / manquants / homonymes, les deux
emplacements de modèles, nœuds chargés, bascule quand Desktop s'ouvre, Annuler et relances qui ne touchent pas
au serveur de Desktop. Tests unitaires avec de faux `installations.json`, `settings.json`, yaml et un faux
serveur.
