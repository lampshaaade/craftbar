; CraftBar-Setup: French texts (added to Inno Setup's French.isl).

[Messages]
WelcomeLabel2=Cet assistant va installer [name/ver] sur votre ordinateur : une barre d'IA générative locale pour PhotoCraft.%n%nIl faut une carte graphique NVIDIA avec au moins 10 Go de mémoire vidéo, environ 30 Go d'espace disque et une connexion internet : ComfyUI, PhotoCraft et les modèles d'IA (environ 22 Go) sont téléchargés pendant l'installation, directement dans le dossier choisi.%n%nSi l'installation est interrompue, relancez l'assistant : il reprendra là où il s'était arrêté.
FinishedLabel=L'installation de [name] est terminée. Lancez-la avec le raccourci « CraftBar ».

[CustomMessages]
OptionsGroup=Composants facultatifs :
VitmatteTask=Affinage des cheveux (ViTMatte, 0,4 Go)
LaunchCraftBar=Lancer CraftBar
NoNvidia=Aucune carte graphique NVIDIA n'a été détectée (nvidia-smi introuvable).%n%nCraftBar a besoin d'une carte NVIDIA avec au moins 10 Go de mémoire vidéo. Continuer quand même ?
LicTitle=Licences des composants
LicDesc=CraftBar télécharge des logiciels et des modèles qui ont leurs propres licences.
LicLabel=Lisez ces licences avant d'utiliser CraftBar, surtout pour un usage commercial :
LicText=CraftBar (cette barre) : licence MIT.%n%nComposants téléchargés pendant l'installation :%n%n• PhotoCraft : MIT ou Apache-2.0%n  https://github.com/storytold/photocraft%n• ComfyUI : GPL-3.0%n  https://github.com/Comfy-Org/ComfyUI%n• Qwen-Image 2.1 (reconditionné par Comfy-Org) : qwen-research, qui limite notamment l'usage commercial%n  https://huggingface.co/Qwen/Qwen-Image-2.1/blob/main/LICENSE%n• SAM 3.1 : licence SAM (Meta)%n  https://huggingface.co/Comfy-Org/sam3.1%n• BiRefNet HR-matting : MIT%n  https://huggingface.co/ZhengPeng7/BiRefNet_HR-matting%n• LaMa (big-lama) : Apache-2.0%n  https://github.com/advimman/lama%n• ViTMatte : Apache-2.0%n  https://huggingface.co/hustvl/vitmatte-base-composition-1k
LicAccept=J'ai lu et j'accepte les licences de ces composants
FreeSpace=Espace libre : %2 Go sur %1 (environ %3 Go nécessaires).
DirSubfolder=Ce dossier contient déjà d'autres fichiers : CraftBar sera installé dans %1.
NotEnoughSpace=Il n'y a que %1 Go libres sur %2. CraftBar a besoin d'environ %3 Go : choisissez un autre dossier ou libérez de la place.
LowSpaceUpdate=Il n'y a que %1 Go libres sur %2. Une installation existe déjà dans ce dossier : seuls les composants manquants seront téléchargés. Continuer ?
ProgTitle=Téléchargement et installation des composants
ProgDesc=Les composants sont téléchargés directement dans %1.
Preparing=Préparation…
CancelBtn=Annuler
RetryBtn=Réessayer
ConfirmCancel=Arrêter le téléchargement ? Les fichiers déjà téléchargés sont conservés : vous pourrez reprendre plus tard.
Cancelling=Arrêt en cours…
Cancelled=Téléchargement arrêté. Les fichiers déjà téléchargés sont conservés : cliquez sur Réessayer, ou relancez l'installateur plus tard, pour reprendre.
FinishedIncomplete=Les composants de CraftBar ne sont pas tous installés. Relancez l'installateur (CraftBar-Setup.exe dans le dossier d'installation) pour reprendre là où il s'est arrêté.
DoneMsg=Tous les composants sont installés.
LeaveUnfinished=Les composants ne sont pas tous installés : CraftBar ne pourra pas fonctionner.%n%nQuitter quand même ? (Relancez l'installateur pour reprendre.)
StartFailed=Impossible de lancer PowerShell : %1
EngineStopped=Le processus d'installation s'est arrêté de façon inattendue (bloqué par un antivirus, ou fermé ?). Les fichiers déjà téléchargés sont conservés : cliquez sur Réessayer pour reprendre. Détails dans %1.
TotalLabel=Total
UnitGB=Go
UnitMB=Mo
UnitMBs=Mo/s
DecSep=,
TimeLeft=reste %1
UninstModels=Supprimer aussi les modèles d'IA (19 Go) ?%n%nSi vous les gardez, une prochaine installation dans ce dossier ne les retéléchargera pas.
UninstOutputs=Supprimer aussi vos images (dossier outputs) ?
UninstPhotoCraftOpen=PhotoCraft est ouvert. Enregistrez votre travail et fermez PhotoCraft, puis cliquez sur OK pour continuer la désinstallation.
DeskTitle=ComfyUI déjà installé
DeskDesc=CraftBar peut utiliser votre ComfyUI Desktop au lieu d'en installer un second.
DeskIntro=ComfyUI Desktop est installé sur ce PC. CraftBar peut s'en servir : il le démarre lui-même, sans fenêtre, et y ajoute seulement ses nœuds (rien n'est modifié dans votre installation).
DeskUse=Utiliser ComfyUI Desktop : %1 (%2, ComfyUI %3)
DeskTooOld= : trop ancien, mettez ComfyUI à jour dans Comfy Desktop (0.46 minimum)
DeskSeparate=Installer un ComfyUI séparé pour CraftBar (environ 2 Go de plus)
DeskModels=Où ranger les modèles de CraftBar (environ 20 Go, ceux déjà présents ne sont pas retéléchargés) ?
DeskModelsDesktop=Avec les modèles de ComfyUI Desktop (%1)
DeskModelsOwn=Dans le dossier de CraftBar (séparés de ComfyUI Desktop, supprimés avec CraftBar)
