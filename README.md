# Barre IA pour PhotoCraft

Barre contextuelle façon Photoshop qui pilote une IA locale (ComfyUI : Qwen-Image 2.1 Turbo, BiRefNet, SAM 3.1) depuis PhotoCraft, sans navigateur.

- Design : `docs/2026-11-28-barre-ia-design.md`
- Plan : `docs/plans/2026-11-28-barre-ia.md`
- Lancement : `H:\AI\PhotoCraft IA.bat`, ou `.venv\Scripts\python -m assistant.app`

## Code

| Fichier | Rôle |
|---|---|
| `assistant/geometry.py` | Calculs purs : cadrage du contexte, taille de génération, masques d'extension, `locate_offset` (FFT), placement de la barre |
| `assistant/prompts.py` | Textes envoyés au modèle |
| `assistant/workflows.py` + `workflows/*.json` | Workflows ComfyUI au format API, avec des `$PLACEHOLDERS` |
| `assistant/pc.py` | Client du canal de contrôle PhotoCraft : export et import de pixels, sélection, masques, recadrage |
| `assistant/comfy.py` | Client ComfyUI : démarrage caché, upload, exécution avec progression, annulation |
| `assistant/actions.py` | Les actions et les variantes |
| `assistant/controller.py` | Choix du mode et de la position de la barre selon l'état de PhotoCraft |
| `assistant/app.py`, `assistant/ui/*` | Fenêtre pywebview et interface HTML/CSS/JS |

## Développement

```
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe pywebview websocket-client pillow numpy pytest pyflakes
.venv\Scripts\python -m pytest            # tests unitaires (sans PhotoCraft ni ComfyUI)
.venv\Scripts\python -m pytest -m live    # tests réels : PhotoCraft (port 7878) et ComfyUI (8188) lancés
```

Variables d'environnement utiles :
- `BARRE_DEBUG=1` : journal dans `H:\AI\logs\barre.log`.
- `BARRE_ALWAYS_SHOW=1` : barre visible même si PhotoCraft n'est pas au premier plan, pour les captures d'écran.

## Limites connues de PhotoCraft 0.23.1, et comment la barre les contourne

- Il ne donne pas la position de la toile à l'écran. Elle est estimée à partir de la fenêtre, du zoom et du centre de vue (`INSETS` dans `pc.py`).
- Il ne donne pas le cadre de recadrage en cours, et il bloque ses commandes pendant un recadrage. « Générer » valide donc le recadrage, puis retrouve l'ancienne image par undo/redo et `locate_offset`. Un cadre tourné est détecté par `match_error` et annulé.
- Il ferme les connexions inactives après 30 s. Le client se reconnecte de lui-même.
