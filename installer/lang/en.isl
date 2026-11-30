; CraftBar-Setup: English texts (added to Inno Setup's Default.isl).

[Messages]
WelcomeLabel2=This will install [name/ver] on your computer: a local generative AI bar for PhotoCraft.%n%nYou need an NVIDIA graphics card with at least 10 GB of video memory, about 30 GB of disk space and an internet connection: ComfyUI, PhotoCraft and the AI models (about 22 GB) are downloaded during the installation, straight into the chosen folder.%n%nIf the installation is interrupted, run this wizard again: it resumes where it stopped.
FinishedLabel=[name] is installed. Start it with the "CraftBar" shortcut.

[CustomMessages]
OptionsGroup=Optional components:
VitmatteTask=Hair refinement (ViTMatte, 0.4 GB)
LaunchCraftBar=Launch CraftBar
NoNvidia=No NVIDIA graphics card was detected (nvidia-smi not found).%n%nCraftBar needs an NVIDIA card with at least 10 GB of video memory. Continue anyway?
LicTitle=Component licences
LicDesc=CraftBar downloads software and models that have their own licences.
LicLabel=Read these licences before using CraftBar, especially for commercial use:
LicText=CraftBar (this bar): MIT licence.%n%nComponents downloaded during the installation:%n%n• PhotoCraft: MIT or Apache-2.0%n  https://github.com/storytold/photocraft%n• ComfyUI: GPL-3.0%n  https://github.com/Comfy-Org/ComfyUI%n• Qwen-Image 2.1 (Comfy-Org repackage): qwen-research, which notably restricts commercial use%n  https://huggingface.co/Qwen/Qwen-Image-2.1/blob/main/LICENSE%n• SAM 3.1: SAM licence (Meta)%n  https://huggingface.co/Comfy-Org/sam3.1%n• BiRefNet HR-matting: MIT%n  https://huggingface.co/ZhengPeng7/BiRefNet_HR-matting%n• LaMa (big-lama): Apache-2.0%n  https://github.com/advimman/lama%n• ViTMatte: Apache-2.0%n  https://huggingface.co/hustvl/vitmatte-base-composition-1k
LicAccept=I have read and accept the licences of these components
FreeSpace=Free space: %2 GB on %1 (about %3 GB needed).
DirSubfolder=This folder already holds other files: CraftBar will be installed in %1.
NotEnoughSpace=Only %1 GB free on %2. CraftBar needs about %3 GB: choose another folder or free some space.
LowSpaceUpdate=Only %1 GB free on %2. An installation already exists in this folder: only the missing components will be downloaded. Continue?
ProgTitle=Downloading and installing the components
ProgDesc=The components are downloaded straight into %1.
Preparing=Preparing…
CancelBtn=Cancel
RetryBtn=Retry
ConfirmCancel=Stop the download? The files already downloaded are kept: you can resume later.
Cancelling=Stopping…
Cancelled=Download stopped. The files already downloaded are kept: click Retry, or run the installer again later, to resume.
FinishedIncomplete=Not all the CraftBar components are installed. Run the installer again (CraftBar-Setup.exe in the installation folder) to resume where it stopped.
DoneMsg=All the components are installed.
LeaveUnfinished=Not all the components are installed: CraftBar will not work.%n%nQuit anyway? (Run the installer again to resume.)
StartFailed=Cannot start PowerShell: %1
EngineStopped=The installation process stopped unexpectedly (blocked by an antivirus, or closed?). The files already downloaded are kept: click Retry to resume. Details in %1.
TotalLabel=Total
UnitGB=GB
UnitMB=MB
UnitMBs=MB/s
DecSep=.
TimeLeft=%1 left
UninstModels=Also delete the AI models (19 GB)?%n%nIf you keep them, a later installation in this folder will not download them again.
UninstOutputs=Also delete your images (outputs folder)?
UninstPhotoCraftOpen=PhotoCraft is open. Save your work and close PhotoCraft, then click OK to continue the uninstallation.
DeskTitle=ComfyUI already installed
DeskDesc=CraftBar can use your ComfyUI Desktop instead of installing a second one.
DeskIntro=ComfyUI Desktop is installed on this PC. CraftBar can use it: it starts it on its own, without a window, and only adds its nodes (nothing in your installation is changed).
DeskUse=Use ComfyUI Desktop: %1 (%2, ComfyUI %3)
DeskTooOld=: too old, update ComfyUI in Comfy Desktop (0.46 or newer)
DeskSeparate=Install a separate ComfyUI for CraftBar (about 2 GB more)
DeskModels=Where should CraftBar's models go (about 20 GB; those already there are not downloaded again)?
DeskModelsDesktop=With ComfyUI Desktop's models (%1)
DeskModelsOwn=In CraftBar's folder (separate from ComfyUI Desktop, removed with CraftBar)
