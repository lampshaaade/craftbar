# Barre IA pour PhotoCraft — design

*28/11/2026. Statut : en attente de validation.*

## Intention

Utiliser l'IA locale (Qwen-Image 2.1 Turbo, BiRefNet, SAM 3.1 via ComfyUI) **sans jamais ouvrir le navigateur**, en choisissant l'action depuis PhotoCraft, avec une ergonomie **aussi proche que possible de Photoshop** (barre des tâches contextuelle + Remplissage génératif). Le remplissage doit être plus « content aware » : il doit se fondre dans l'image.

## Objectifs

Cinq actions, comme dans Photoshop :

| Action | Quand | Résultat dans PhotoCraft |
|---|---|---|
| **Sélectionner le sujet** | pas de sélection | une **vraie sélection** (fourmis) autour du sujet principal |
| **Supprimer l'arrière-plan** | pas de sélection | **masque de fusion** sur le calque actif (le calque d'arrière-plan devient un calque normal) |
| **Générer une image** | pas de sélection | nouveau calque « Image générée » qui couvre la toile, à partir d'un texte |
| **Remplissage génératif** | sélection active | nouveau calque « <consigne> » masqué par la sélection ; consigne vide = retirer et reconstruire le fond |
| **Sélection IA par texte** (en plus de Photoshop) | toujours | sélection de l'objet décrit (« sky », « person ») |
| **Extension générative** | outil Recadrage avec un cadre qui dépasse l'image ; ou menu « Étendre… » | la toile est agrandie et un nouveau calque « Extension générative » remplit la zone ajoutée ; les pixels d'origine ne sont pas touchés |

- **3 variantes** par génération, comme Photoshop. On les parcourt avec ‹ 1/3 › dans la barre, et le calque est remplacé à chaque changement. « Générer » relance 3 nouvelles variantes.
- Un seul lanceur : « PhotoCraft IA.bat » démarre ComfyUI **sans fenêtre ni navigateur**, puis PhotoCraft avec le canal de contrôle, puis la barre.
- Progression visible dans la barre (barre de progression, bouton Annuler).

## Non-objectifs

- Pas de vrai panneau intégré à PhotoCraft : impossible, les plugins WASM n'ont ni réseau, ni UI, ni texte.
- L'extension générative ne gère pas un cadre de recadrage **tourné** (`crop_angle` ≠ 0) : la barre affiche « Redressez le cadre pour l'extension générative ».
- Pas d'historique des variantes après fermeture de la barre.

## Anti-objectifs

- Une barre qui gêne : elle ne doit jamais voler le focus clavier à PhotoCraft quand on ne tape pas dedans, et elle ne doit jamais rester par-dessus une autre application.
- Modifier les pixels existants de l'utilisateur. Tout résultat arrive sur un **nouveau calque** ou un **masque**, ce qui se défait en une étape.

## Contraintes (vérifiées)

- PhotoCraft 0.23.1 : canal de contrôle JSON sur 127.0.0.1:7878 (jeton dans `H:\AI\photocraft-bridge\control.token`), pixels échangés en PNG dans ce même dossier. Commandes disponibles : `ui.inspect` (dont `rects.canvas.<i>` = position écran de la toile), `document.inspect` (`hasSelection`, `selectionBounds`, `activeLayer`), `channel.duplicate`, `select.loadSelection {layer, channel:"mask"}`, `layer.layerMask.revealSelection`, `layer.copyToDocument`, `app.open`, `app.save`.
- Machine : RTX 3080 10 Go, 32 Go de RAM. Qwen 2.1 Turbo int8 : ~26 s pour la première image (chargement), plus rapide ensuite.
- Modèles présents dans `H:\AI\models`. À ajouter : `birefnet.safetensors` (Comfy-Org/BiRefNet, nœuds natifs `LoadBackgroundRemovalModel` / `RemoveBackground`).

## Approches envisagées

1. **Mini-barre flottante à côté de PhotoCraft** — **choisie par l'utilisateur.** Retour visuel, boutons, champ de texte.
2. Commandes tapées dans les notes : tout reste dans PhotoCraft, mais pas de boutons ni de retour.
3. Fausses entrées dans le menu Filtre via un plugin vide : fragile, laisse des étapes d'annulation parasites, et le texte passe quand même par une note.

## Le comment

### Apparence (calquée sur la barre contextuelle de Photoshop)

Une barre sombre aux coins arrondis, sans cadre, toujours au premier plan **seulement quand PhotoCraft est au premier plan**. Elle se place **sous la sélection** si elle existe, sinon en bas au centre de la toile. Sa position est calculée à partir de `rects.canvas`, du zoom et de `selectionBounds`. Elle a une poignée pour la déplacer et un menu ⋯ (Épingler la position, Réinitialiser la position, Masquer).

```
Sans sélection
┌──────────────────────────────────────────────────────────────────────┐
│ ⠿ │ ◎ Sélectionner le sujet │ ⌫ Supprimer l'arrière-plan │ ✦ Générer une image │ ⋯ │
└──────────────────────────────────────────────────────────────────────┘

Avec sélection → clic sur Remplissage génératif
┌──────────────────────────────────────────────────────────────────────┐
│ ⠿ │ ✦ [ Ajoutez une consigne (facultatif)…            ] [Générer] │ ✕ │ ⋯ │
└──────────────────────────────────────────────────────────────────────┘

Après génération
┌──────────────────────────────────────────────────────────────────────┐
│ ⠿ │ ‹ 2/3 › │ [ un voilier au coucher du soleil          ] [Générer] │ ⋯ │
└──────────────────────────────────────────────────────────────────────┘

Pendant le calcul
┌──────────────────────────────────────────────────────────────────────┐
│ ⠿ │ Génération… ▓▓▓▓▓▓▓░░░░░ 2/3                        │ Annuler │
└──────────────────────────────────────────────────────────────────────┘
```

Avec sélection, la barre propose aussi, comme Photoshop : **Remplissage génératif · Inverser · Désélectionner · Sélection IA par texte**.

### Architecture

- **Application compagnon** en Python 3.12 (venv `uv` dans `H:\AI\Assistant\.venv`), interface **pywebview** (HTML/CSS, pour imiter fidèlement le style Photoshop). La fenêtre est frameless et transparente.
- Elle surveille PhotoCraft environ 4 fois par seconde (`document.inspect`, `ui.inspect`) pour savoir s'il y a une sélection et où placer la barre.
- Elle pilote PhotoCraft directement. Les fonctions d'échange (exporter l'image ou la sélection en PNG, placer un calque à une position, transformer un masque en sélection) reprennent la logique éprouvée de `ComfyUI-Photocraft-Bridge/nodes.py`.
- Elle pilote ComfyUI par son API HTTP et websocket (`/upload/image`, `/prompt`, progression, `/view`, `/interrupt`). Les workflows sont stockés en **format API** dans `H:\AI\Assistant\workflows\*.json`, et la barre ne fait qu'y injecter l'image, la consigne, la graine et les tailles.
- Les workflows ComfyUI existants (pont et navigateur) restent utilisables. La barre ne les casse pas.

### Workflows

- **Sujet / Arrière-plan** : BiRefNet → masque. *Sujet* : le masque devient la sélection (calque temporaire avec masque → `select.loadSelection` → suppression du calque temporaire). *Arrière-plan* : même sélection, puis `layer.layerMask.revealSelection` sur le calque actif.
- **Sélection par texte** : SAM 3.1 (`SAM3_Detect`), même mécanisme. La consigne doit être en anglais ; la barre l'indique dans le champ.
- **Générer une image** : Qwen 2.1 Turbo, texte vers image, 8 étapes, CFG 1, `ManualSigmas` du template officiel. Taille : le ratio de la toile, environ 1 Mpx, multiple de 16, remis à l'échelle de la toile.
- **Remplissage génératif « content aware »** :
  - **Contexte** : recadrage autour de la sélection, agrandi de max(128 px, 50 % du côté le plus long de la sélection), dans la limite de la toile, puis mis à environ 1 Mpx (multiple de 16).
  - **Modèle** : Qwen 2.1 Turbo en mode édition. L'image de contexte sert de référence et le masque est appliqué au latent (`SetLatentNoiseMask`), comme dans l'exemple Qwen 2.1 du pont.
  - **Consigne** : si l'utilisateur écrit « un voilier », la consigne devient « In the masked area, add: un voilier. Match the lighting, perspective, colours and grain of the surrounding image. » Si elle est vide, elle devient « Remove the content of the masked area and reconstruct the background so it blends seamlessly with its surroundings. »
  - **Raccord** : à la remise en place, le masque du calque est la sélection **adoucie** (contour progressif d'environ 2 % du côté de la sélection, au moins 4 px). Tout ce qui sort de la sélection est jeté, comme dans Photoshop.

### Extension générative

**Depuis l'outil Recadrage (comme Photoshop)** : quand l'outil Recadrage a un cadre en attente (`ui.inspect` › `toolOptions.crop_rect`) qui dépasse l'image, la barre IA **vient se coller à droite de la barre contextuelle de PhotoCraft** (`ui.inspect` › `taskBar.rect`), à la même hauteur :

```
[barre Recadrage de PhotoCraft : ⠿ Préréglage ▾ Redresser ⋯ Annuler Valider]  [✦ Extension générative [consigne facultative…] Générer]
```

« Valider » de PhotoCraft garde son comportement normal (recadrage classique). « Générer » applique le cadre et agrandit la toile en transparent, puis remplit la zone ajoutée.

**Depuis la barre IA (sans outil Recadrage)** : bouton ⋯ › « Étendre… », avec les choix +25 % ou +50 % de chaque côté, ou un format cible (1:1, 4:5, 16:9, 9:16) centré sur l'image. Ensuite, même traitement.

**Traitement** :
- Le masque correspond à la zone ajoutée, avec un débord de 8 px vers l'intérieur de l'image d'origine pour le raccord.
- Le modèle reçoit toute la toile agrandie, ramenée à environ 1 Mpx. La zone générée est remise à l'échelle de la toile, et seule la zone masquée est conservée.
- Consigne : avec texte, « Extend the image outward into the empty area, adding: {texte}. Continue the scene seamlessly with consistent lighting, perspective and style. » Sans texte, « Extend the image outward into the empty area, continuing the scene seamlessly with consistent lighting, perspective and style. »
- Le résultat est un calque « Extension générative », avec 3 variantes et les flèches ‹ › comme pour le remplissage.

### Variantes

Les 3 variantes sont générées l'une après l'autre (graines différentes), et la première s'affiche dès qu'elle est prête. La barre garde les PNG en mémoire. Changer de variante remplace les pixels du calque généré (suppression du calque, puis recréation à la même place et au même rang).

## Laissé au constructeur

- La disposition interne du code et les tests.
- Le style exact (couleurs, icônes), en restant proche de la barre contextuelle de Photoshop en thème sombre.
- Le comportement si l'utilisateur modifie le document pendant une génération : par défaut, le résultat est quand même placé dans le document d'origine, retrouvé par ses calques, comme le fait le pont.

## Décisions prises par Claude (à vérifier par l'utilisateur)

- Python et pywebview plutôt qu'une application native : c'est le plus rapide à construire et le plus fidèle visuellement.
- 3 variantes par défaut (comme Photoshop). Le nombre est réglable dans le menu ⋯ (1 à 4).
- BiRefNet pour Sujet et Arrière-plan, plutôt que les commandes internes `select.subject` et `layer.removeBackground` de PhotoCraft, dont la qualité est inconnue. Le menu ⋯ permettra de basculer sur la version PhotoCraft pour comparer.
- ComfyUI tourne sans fenêtre. Ses journaux vont dans `H:\AI\logs\comfyui.log`.

## Ajout du 28/11/2026 : Générer un arrière-plan (validé par l'utilisateur)

- **Bouton** « Générer un arrière-plan » dans la barre sans sélection, comme dans Photoshop après « Supprimer l'arrière-plan ».
- **Sujet** : le calque actif, qui doit avoir de la transparence ou un masque. Sinon, la barre affiche « Sélectionnez le calque détouré ».
- **Consigne** : obligatoire (« Décrivez l'arrière-plan »). Texte envoyé au modèle : « Replace everything except the subject with this background: {texte}. Keep the subject exactly where it is, with the same size and pose. Match the lighting, perspective and colours, and add a natural contact shadow under the subject. »
- **Génération** : Qwen 2.1 Turbo en mode remplissage, sur toute la toile. Le masque de génération couvre tout sauf le cœur du sujet (alpha érodé de max(2 px, 0,4 % du côté), seuil 250), pour que le fond se prolonge sous les contours semi-transparents. La référence et l'image de départ montrent le sujet sur un fond gris 128.
- **Résultat** : un calque « Arrière-plan : {texte} » qui couvre la toile, placé juste sous le sujet. Le sujet et les autres calques ne sont pas modifiés. 3 variantes, flèches ‹ › et nouvelle consigne comme pour les autres actions.

## Ajout du 28/11/2026 : Harmoniser (fait en autonomie, à valider par l'utilisateur)

- **Bouton** « Harmoniser » (barre sans sélection, et menu ⋯). Il ouvre un panneau avec le sens (**Sujet → fond** ou **Fond → sujet**), des cases **Densité** (moyenne L), **Définition** (écart type L), **Balance des blancs** (moyennes a/b) et **Saturation** (dispersion a/b), un curseur **Intensité** (70 % par défaut) et une option **IA Qwen**.
- **Sujet** = le calque actif détouré ; **fond** = le calque juste en dessous. Le fond est mesuré là où le sujet ne le couvre pas.
- **Sans IA** : transfert statistique en Lab, avec des limites « compositing » pour transposer l'écart d'éclairage sans recopier les couleurs : balance des blancs à la moitié de l'écart, contraste ×0,6 à ×1,6, saturation ×0,7 à ×1,4. Le résultat est un calque (« Sujet harmonisé » ou « Fond harmonisé ») placé au-dessus du calque corrigé, avec le masque du sujet le cas échéant.
- **IA Qwen** : retouche légère (img2img) avec la fin du planning Turbo, 2 à 6 pas selon l'intensité. Le masque couvre le sujet, ou le fond hors du cœur du sujet. La consigne cite les aspects cochés. 3 variantes.

## Ajout du 29/11/2026 : Harmoniser en calques de réglage (validé par l'utilisateur)

- **Nouveau mode de résultat par défaut** : « Calques de réglage ». Il crée, écrêtés sur le calque corrigé (dans cet ordre) :
  - **Courbes** « Harmo · Densité/Définition » : une droite qui accorde la luminosité moyenne et le contraste ;
  - **Balance des couleurs** « Harmo · Balance des blancs », par zone tonale (ombres, tons moyens, hautes lumières) : la moitié de l'écart de dominante, triplets recentrés pour ne pas buter à ±100 ;
  - **Teinte/Saturation** « Harmo · Saturation » : la saturation globale.
- **Valeurs réglées en boucle fermée** : on crée le calque, on exporte la composition, on mesure dans la région visée, on corrige avec `layer.setAdjustment`, jusqu'à 4 passes. Les formules internes de PhotoCraft ne sont pas documentées, donc la boucle fonctionne quelles qu'elles soient (testée contre un faux PhotoCraft aux gains inconnus).
- Le mode « Pixels » (calque fusionné) et l'option IA Qwen restent disponibles. Le réglage par gamme de couleurs dans Teinte/Saturation est reporté.

## Ajout du 29/11/2026 : détourage plus propre (validé par l'utilisateur)

- **Modèle** : BiRefNet est conservé. Comparé sur le chien et le chat, lucida rendait le chien semi-transparent et coupait les moustaches du chat.
- **Recalage** : filtre guidé couleur sur l'image en pleine résolution, utilisé seulement si l'image dépasse 1,6 fois la résolution du modèle (1024 px). En dessous, le bord du modèle est déjà net et le filtre ne faisait que l'adoucir (vérifié sur le chien en 1500 px).
- **Nettoyage** : les îlots inférieurs à 5 % de la plus grande partie sont supprimés, et les trous fermés inférieurs à 1 % de l'image sont bouchés.
- **Décontamination** : la couleur de l'ancien fond (moyenne locale des pixels sûrs du fond) est retirée des pixels semi-transparents. Le résultat est un calque « Sujet détouré » ; le calque d'origine est masqué sans être modifié.
- **Harmoniser** et la recherche du « fond » ignorent les calques masqués : `layer_below` saute l'original caché.

## Ajout du 29/11/2026 : détourage HR + ViTMatte (demandé par l'utilisateur, ajusté après essais)

- **Nœuds ComfyUI maison** (`comfy_nodes/barre_ia_matting`, liés par jonction dans `ComfyUI/custom_nodes`) :
  - `BarreIA_RemoveBackgroundHR` : le BiRefNet de ComfyUI à une résolution choisie. BiRefNet_HR-matting tourne en 2048 px avec normalisation ImageNet, alors que le nœud intégré est fixé à 1024.
  - `BarreIA_ViTMatteRefine` : trimap tiré du masque, ViTMatte appliqué uniquement à la bande de contour, par tuiles de 768 px. La VRAM est libérée avant et rendue après.
- **Essais sur le chien et le chat, avec nettoyage et décontamination** :
  - HR 2048 seul est le meilleur : moustaches fines et nettes au lieu d'amas remplis de fond, pattes propres.
  - HR + ViTMatte adoucit la fourrure, mais estompe les moustaches et inclut l'ombre sous les pattes.
  - Le mode par défaut est donc **HR seul** ; ViTMatte devient l'option « Affiner les cheveux » du menu ⋯ (écart par rapport à la demande « les deux enchaînés », expliqué à l'utilisateur).

## Ajout du 29/11/2026 : Supprimer l'objet (validé dans son principe, à valider sur le cas réel)

- **Bouton** « Supprimer l'objet » en mode sélection : la sélection grossière est faite à la main.
- **Détection de l'objet** : SAM 3.1 avec des points, le centre de la sélection en positif. Une boîte englobante choisissait le plafond autour du haut-parleur. On essaie d'abord le point central seul, puis le centre et 8 points de pourtour en négatif. Le résultat n'est retenu que s'il couvre entre 3 et 85 % de la sélection ; sinon c'est toute la sélection qui est effacée.
- **Ombre portée** : un premier LaMa sur toute la sélection donne le fond sans objet. Les pixels à moins de 0,88 fois cette luminance, proches de l'objet, sont rattachés à son ombre.
- **Effacement** : LaMa (nœud maison `BarreIA_LamaInpaint`, big-lama), recadrage de contexte réduit à 1024 px au maximum, raccord de teinte (diffusion de l'écart mesuré autour), grain recalé sur les environs, puis calque masqué « Objet supprimé ».
- **Autres versions** : Qwen retravaille le résultat LaMa par img2img à 55 %, avec le même traitement des bords. Partir d'une zone grise produisait des silhouettes fantômes.
- **Mesure de référence** (`tools/bench_remove.py`) : intérieurs générés, objets collés avec leur ombre, erreur mesurée contre l'image propre. Sur 4 cas, l'outil fait mieux que LaMa sur toute la sélection.
