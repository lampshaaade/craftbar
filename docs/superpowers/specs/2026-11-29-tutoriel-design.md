# Tutoriel de CraftBar — conception courte

Date : 2026-11-29. Statut : validé.

**Intention.** CraftBar va être partagé : un nouvel utilisateur doit comprendre sans aide comment déclencher les
fonctions, en particulier qu'il faut une sélection avant un remplissage génératif et que l'extension de la toile
passe par l'outil Recadrage.

**Objectifs.** Un tutoriel en 6 pages, affiché au premier lancement (dès que PhotoCraft est au premier plan), qu'on
peut revoir via « Revoir le tutoriel » dans le menu ⋯. « Passer » le ferme et compte comme vu. Texte en français,
comme le reste de la barre.

**Non-objectifs.** Visite interactive réagissant aux actions réelles dans PhotoCraft ; traduction.

**Approches.** (1) Fenêtre de pages illustrées — retenue : simple, robuste, lisible. (2) Visite interactive avec
bulles — écartée pour l'instant : complexe et fragile (dépend de l'état de PhotoCraft). (3) Texte dans la barre
elle-même — écarté : trop petite.

**Conception.**
- Une seconde fenêtre pywebview (`CraftBar · Tutoriel`, ~560 × 440, même style sombre que la barre), sans cadre
  système mais avec poignée de déplacement, centrée sur la fenêtre de PhotoCraft, appartenant à PhotoCraft comme
  la barre ; une seule à la fois.
- Pages (illustration SVG schématique de PhotoCraft et de la barre + 2 ou 3 lignes) :
  1. Bienvenue : la barre suit ce que vous faites dans PhotoCraft et propose les actions utiles.
  2. Sans sélection : Sélectionner le sujet, Supprimer l'arrière-plan, Générer une image.
  3. Avec une sélection : Remplissage génératif (consigne facultative : vide = effacer et reconstruire le fond) ;
     Supprimer l'objet avec une sélection grossière autour.
  4. Étendre la toile : outil Recadrage, tirer le cadre au-delà de l'image, « Extension générative » ; ou les
     formats rapides du menu ⋯.
  5. Arrière-plan et couleurs : sélectionner le calque détouré → « Générer un arrière-plan » ; « Harmoniser ».
  6. Variantes : ×1 / ×3, ‹ › pour comparer, ✕ pour fermer ; resélectionner le calque les fait revenir ; menu ⋯
     (options, « Revoir le tutoriel »).
- Navigation : « Passer », « ‹ Précédent », « Suivant › » (« C'est parti » sur la dernière page), points de
  position ; flèches du clavier et Échap.
- Mémoire : `tutorial_done: true` dans `craftbar_settings.json` à la fermeture (fin ou « Passer »).
- Le tutoriel n'empêche pas d'utiliser la barre.
