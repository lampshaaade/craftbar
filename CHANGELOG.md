# Notes de version

## 0.2.0 — 30 novembre 2026

### ComfyUI Desktop
- **CraftBar se branche sur ComfyUI Desktop déjà installé** au lieu d'installer un second ComfyUI. L'assistant
  le détecte (et propose le choix s'il y en a plusieurs), refuse une version trop ancienne (0.46 minimum) en
  expliquant comment la mettre à jour dans Comfy Desktop, et ajoute seulement les nœuds de CraftBar : rien n'est
  installé dans le Python de Desktop ni modifié dans ses réglages.
- **Modèles partagés** : les modèles déjà présents chez Desktop ne sont pas retéléchargés ; ceux qui manquent vont
  dans son dossier de modèles (utilisables aussi dans vos workflows). Un fichier du même nom mais différent n'est
  jamais écrasé : celui de CraftBar va dans un sous-dossier `craftbar`.
- **Sans fenêtre** : la barre démarre elle-même le ComfyUI de Desktop, caché. Si vous ouvrez Comfy Desktop, la
  barre passe sur son serveur en quelques secondes (jamais deux ComfyUI en même temps) et ne le relance ni ne
  l'arrête jamais.
- La désinstallation retire seulement ce que CraftBar a ajouté chez Desktop (le lien vers ses nœuds, les modèles
  qu'il a téléchargés).

### Divers
- **Message clair quand un modèle manque** dans ComfyUI, au lieu de l'erreur brute.
- Au démarrage, la barre signale un ComfyUI trop ancien ou des nœuds de CraftBar non chargés.

## 0.1.1 — 30 novembre 2026

### Détourage
- **Plus de blocage sur les grandes images.** BiRefNet à 2048 px demande près de 9 Go de mémoire vidéo : partagée
  avec PhotoCraft et Windows, une carte de 10 Go débordait en mémoire partagée (GPU à 100 % pendant des minutes).
  Le détourage choisit maintenant sa résolution selon la mémoire réellement libre (2048, 1792 ou 1536 px), calcule
  en fp16, et refait le calcul à 1024 px s'il dépasse 20 s.
- **Seul le calque sélectionné est concerné.** « Supprimer l'arrière-plan » travaille sur le calque sélectionné
  seul : les calques au-dessus, visibles ou non, ne changent plus le masque et ne se retrouvent plus dans le
  calque détouré. Un calque vide est signalé.
- **Les reflets dans les yeux restent opaques.** Un reflet blanc sur la pupille n'est plus pris pour du fond
  vu à travers un trou (les vrais trous, entre les doigts ou dans un bracelet, s'ouvrent toujours).
- **Affinage des contours plus rapide** : la décontamination des couleurs du bord passe d'environ 12 s à 3 s
  sur une photo de 7 Mpx, pour un rendu identique.
- **Nouvelle option « Détourer en masque de fusion »** (menu ⋯) : au lieu de créer un calque détouré, le sujet
  devient le masque de fusion du calque d'origine (réversible ; les bords gardent la teinte de l'ancien fond).

### Annulation et relance
- **« Annuler » arrête vraiment un calcul.** Le détourage vérifie l'annulation avant chaque couche du modèle ;
  un calcul qui l'ignore malgré tout est arrêté en relançant ComfyUI après 10 s.
- **Icône près de l'horloge** (clic droit) : relancer ComfyUI, relancer la barre, relancer les deux, tout
  quitter. PhotoCraft n'est jamais fermé depuis ce menu.

### Fenêtres
- **Plus de terminal au lancement.** L'environnement Python créé par uv lançait la barre avec une console ;
  l'installateur (et les mises à jour) y place désormais le vrai `pythonw.exe`, sans fenêtre.
- **Plus de bouton CraftBar dans la barre des tâches** : la barre est un panneau d'outil, l'icône près de
  l'horloge la remplace.

## 0.1.0 — 30 novembre 2026

Première version publique : installateur web `CraftBar-Setup.exe` (français/anglais, sans droits
administrateur, chaque fichier vérifié par SHA-256, reprise des téléchargements), mises à jour en un clic
depuis le menu ⋯, tutoriel au premier lancement.
