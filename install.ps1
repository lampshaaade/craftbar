<#
.SYNOPSIS
  Installs everything CraftBar needs next to this repository: ComfyUI (portable), PhotoCraft (portable),
  the AI models, the bar's Python environment, and a launcher.

.DESCRIPTION
  Layout (default <root> = the folder that contains this repository):
    <root>\CraftBar\       this repository (the bar)
    <root>\ComfyUI\        ComfyUI portable (NVIDIA)
    <root>\PhotoCraft\     PhotoCraft portable
    <root>\models\         shared model folders (ComfyUI reads them through extra_model_paths.yaml)
    <root>\photocraft-bridge\, outputs\, logs\
  Safe to run again: finished downloads are kept (size checked), interrupted ones resume, every
  download is checked against its SHA-256, existing installs are left alone.

.PARAMETER Root
  Where to install. Default: the parent folder of this repository.
.PARAMETER SkipModels
  Do not download the AI models (~19 GB).
.PARAMETER SkipViTMatte
  Do not download ViTMatte (only used by the optional "refine hair" setting).
.PARAMETER NoShortcut
  Do not create the 'PhotoCraft CraftBar' shortcuts.
.PARAMETER Yes
  Do not ask for confirmation.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\install.ps1
#>
param(
    [string]$Root = (Split-Path -Parent $PSScriptRoot),
    [switch]$SkipModels,
    [switch]$SkipViTMatte,
    [switch]$NoShortcut,
    [switch]$Yes
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is very slow with its progress bar
$Repo = $PSScriptRoot
$Root = [IO.Path]::GetFullPath($Root)

$ComfyUrl = 'https://github.com/Comfy-Org/ComfyUI/releases/download/v0.46.0/ComfyUI_windows_portable_nvidia.7z'
$PhotoCraftUrl = 'https://github.com/storytold/photocraft/releases/download/v0.23.1/photocraft-0.23.1-windows-x64-portable.zip'
$SevenZipUrl = 'https://www.7-zip.org/a/7zr.exe'
# Windows' own tools (another curl or tar on the PATH, e.g. Git's, may behave differently)
$Curl = Join-Path $env:SystemRoot 'System32\curl.exe'
$Tar = Join-Path $env:SystemRoot 'System32\tar.exe'

$HF = 'https://huggingface.co'
$Models = @(
    @{ Path = 'diffusion_models\qwen_image_2.1_turbo_int8_convrot.safetensors'; Size = 7256787829
       Sha = '8144a0182964aa8403ad6dbc011db837304167d235161b9aabaa8532e967314c'
       Url = "$HF/Comfy-Org/Qwen-Image-2.1/resolve/main/diffusion_models/qwen_image_2.1_turbo_int8_convrot.safetensors" },
    @{ Path = 'text_encoders\qwen3vl_8b_int8_convrot.safetensors'; Size = 9350798360
       Sha = '8bfd0f6e12abf2d2d697ecc888e5e90b0d6741d6708f05799f53afa560452e8f'
       Url = "$HF/Comfy-Org/Qwen-Image-2.1/resolve/main/text_encoders/qwen3vl_8b_int8_convrot.safetensors" },
    @{ Path = 'vae\qwen_image_2.1_vae_bf16.safetensors'; Size = 675509688
       Sha = 'bb21f7473051e1ac368515dd3f2e15cd44d7a11748ee8823e1ddca3e4876b7c9'
       Url = "$HF/Comfy-Org/Qwen-Image-2.1/resolve/main/vae/qwen_image_2.1_vae_bf16.safetensors" },
    @{ Path = 'background_removal\birefnet_hr_matting.safetensors'; Size = 444473596
       Sha = 'a5a4de698739ea5e0e8bbab28e1b293dde95092b87a442d566cbc585c53cef55'
       Url = "$HF/ZhengPeng7/BiRefNet_HR-matting/resolve/main/model.safetensors" },
    @{ Path = 'checkpoints\sam3.1_multiplex_fp16.safetensors'; Size = 1745546848
       Sha = '9ba99c92703c2e8b4f47de2d34a539bb8e18923049e238b780d70dbe6368eb03'
       Url = "$HF/Comfy-Org/sam3.1/resolve/main/checkpoints/sam3.1_multiplex_fp16.safetensors" },
    @{ Path = 'inpaint\big-lama.pt'; Size = 205669692
       Sha = '344c77bbcb158f17dd143070d1e789f38a66c04202311ae3a258ef66667a9ea9'
       Url = 'https://github.com/Sanster/models/releases/download/add_big_lama/big-lama.pt' }
)
$ViTMatte = @(
    @{ Path = 'vitmatte\vitmatte-base-composition-1k\config.json'; Size = 783
       Sha = '67d70e8cbd850adfde5714af6e1b4078cd266b8867a362cdf6023f1f9e045634'
       Url = "$HF/hustvl/vitmatte-base-composition-1k/resolve/main/config.json" },
    @{ Path = 'vitmatte\vitmatte-base-composition-1k\preprocessor_config.json'; Size = 284
       Sha = '0db558038b96a3f5c97e46d4ec8966fcc479e9aa58a391bca60b5094a5f7fee0'
       Url = "$HF/hustvl/vitmatte-base-composition-1k/resolve/main/preprocessor_config.json" },
    @{ Path = 'vitmatte\vitmatte-base-composition-1k\pytorch_model.bin'; Size = 386836309
       Sha = 'b2521bcc4b719fb24611c39605b6642162fd7502e69b3cc846506ca921757b41'
       Url = "$HF/hustvl/vitmatte-base-composition-1k/resolve/main/pytorch_model.bin" }
)

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }
function Info($text) { Write-Host "    $text" }
function Warn($text) { Write-Host "    ! $text" -ForegroundColor Yellow }

function Get-Sha256($File) {
    <# .NET directly: Get-FileHash is missing from some PowerShell 5.1 sessions. #>
    $stream = [IO.File]::OpenRead($File)
    try { $bytes = [Security.Cryptography.SHA256]::Create().ComputeHash($stream) } finally { $stream.Dispose() }
    return (($bytes | ForEach-Object { $_.ToString('x2') }) -join '')
}

function Get-Download($Url, $Dest, [long]$Size = 0, [string]$Sha = '') {
    <# Resumable download (curl.exe ships with Windows 10+), then size and SHA-256 check. #>
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Dest) | Out-Null
    if ((Test-Path $Dest) -and ($Size -eq 0 -or (Get-Item $Dest).Length -eq $Size)) {
        Info "already there: $(Split-Path -Leaf $Dest)"
        return
    }
    $part = "$Dest.part"
    Info "downloading $(Split-Path -Leaf $Dest)$(if ($Size) { ' ({0:N1} GB)' -f ($Size / 1GB) })"
    & $Curl -L --fail --retry 5 --retry-delay 5 -C - --progress-bar -o $part $Url
    if ($LASTEXITCODE -ne 0) { throw "Download failed ($LASTEXITCODE): $Url" }
    if ($Size -and (Get-Item $part).Length -ne $Size) { throw "Wrong size for $Dest; run the installer again to resume." }
    if ($Sha) {
        Info 'checking SHA-256...'
        $h = Get-Sha256 $part
        if ($h -ne $Sha) { Remove-Item $part; throw "Checksum mismatch for $Dest (file removed, run again)." }
    }
    Move-Item -Force $part $Dest
}

# ---------------------------------------------------------------------------------------------------
Write-Host "CraftBar installer" -ForegroundColor Green
Info "repository : $Repo"
Info "install to : $Root"

Step 'Checking this computer'
if ($env:OS -ne 'Windows_NT') { throw 'Windows only.' }
$gpu = $null
try { $gpu = & nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits 2>$null } catch { }
if (-not $gpu) { throw 'No NVIDIA GPU found (nvidia-smi). ComfyUI portable for NVIDIA is required.' }
$name, $vram = ($gpu | Select-Object -First 1).Split(',')
Info ("GPU: {0}, {1:N1} GB VRAM" -f $name.Trim(), ([double]$vram / 1024))
if ([double]$vram -lt 9500) { Warn 'Less than 10 GB of VRAM: generation will be slow or fail.' }
$ram = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB
Info ("RAM: {0:N0} GB" -f $ram)
if ($ram -lt 30) { Warn 'Less than 32 GB of RAM: the models may not fit.' }
New-Item -ItemType Directory -Force -Path $Root | Out-Null
$free = (Get-PSDrive -Name ($Root.Substring(0, 1))).Free / 1GB
Info ("free space on {0}: {1:N0} GB (about 30 GB needed)" -f $Root.Substring(0, 2), $free)
if ($free -lt 30) { throw 'Not enough free disk space.' }
if (-not (Test-Path $Curl) -or -not (Test-Path $Tar)) { throw 'curl.exe / tar.exe not found in System32 (Windows 10 1803 or later needed).' }

if (-not $Yes) {
    Write-Host ''
    Write-Host 'The models are downloaded from Hugging Face and GitHub under their own licences' -ForegroundColor Yellow
    Write-Host '(Qwen-Image 2.1: qwen-research; SAM 3.1: SAM licence; BiRefNet: MIT; LaMa, ViTMatte: Apache-2.0).' -ForegroundColor Yellow
    Write-Host 'Read them before use. See README.md.' -ForegroundColor Yellow
    $answer = Read-Host 'Continue? [y/N]'
    if ($answer -notmatch '^(y|yes|o|oui)$') { Write-Host 'Cancelled.'; exit 1 }
}

$Downloads = Join-Path $Root 'downloads'
$Comfy = Join-Path $Root 'ComfyUI'
$PhotoCraft = Join-Path $Root 'PhotoCraft'
$ModelsDir = Join-Path $Root 'models'
$Bridge = Join-Path $Root 'photocraft-bridge'

# ---------------------------------------------------------------------------------------------------
Step 'ComfyUI (portable, NVIDIA)'
if (Test-Path (Join-Path $Comfy 'python_embeded\python.exe')) {
    Info "already installed in $Comfy"
} else {
    $seven = Join-Path $Downloads '7zr.exe'
    Get-Download $SevenZipUrl $seven
    $archive = Join-Path $Downloads 'ComfyUI_windows_portable_nvidia.7z'
    Get-Download $ComfyUrl $archive 2085169944
    $tmp = Join-Path $Downloads 'comfy-extract'
    if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
    Info 'extracting (a few minutes)...'
    & $seven x $archive "-o$tmp" -y | Out-Null
    if ($LASTEXITCODE -ne 0) { throw '7-Zip could not extract ComfyUI.' }
    $top = Get-ChildItem $tmp -Directory | Where-Object { Test-Path (Join-Path $_.FullName 'python_embeded') } | Select-Object -First 1
    if (-not $top) { throw 'Unexpected ComfyUI archive layout.' }
    Move-Item $top.FullName $Comfy
    Remove-Item -Recurse -Force $tmp
}
$extra = @"
# Written by CraftBar's install.ps1: models live outside ComfyUI (they survive its updates).
craftbar:
    base_path: $($ModelsDir.Replace('\', '/'))/
    is_default: true
    checkpoints: checkpoints/
    diffusion_models: |
        diffusion_models/
        unet/
    text_encoders: text_encoders/
    clip: text_encoders/
    vae: vae/
    loras: loras/
    upscale_models: upscale_models/
    model_patches: model_patches/
    background_removal: background_removal/
"@
$yaml = Join-Path $Comfy 'ComfyUI\extra_model_paths.yaml'
$modelsFwd = $ModelsDir.Replace('\', '/')
if ((Test-Path $yaml) -and ((Get-Content -Raw $yaml) -match [regex]::Escape($modelsFwd))) {
    Info 'extra_model_paths.yaml already points to the models folder'
} else {
    if (Test-Path $yaml) { Copy-Item -Force $yaml "$yaml.bak"; Info 'previous extra_model_paths.yaml saved as .bak' }
    Set-Content -Encoding UTF8 -Path $yaml -Value $extra
    Info 'extra_model_paths.yaml written'
}
$node = Join-Path $Comfy 'ComfyUI\custom_nodes\craftbar_nodes'
if (-not (Test-Path $node)) {
    New-Item -ItemType Junction -Path $node -Target (Join-Path $Repo 'comfy_nodes\craftbar_nodes') | Out-Null
    Info 'custom node linked: craftbar_nodes'
} else { Info 'custom node already linked' }

# ---------------------------------------------------------------------------------------------------
Step 'PhotoCraft (portable)'
if (Test-Path (Join-Path $PhotoCraft 'photocraft.exe')) {
    Info "already installed in $PhotoCraft"
} else {
    $zip = Join-Path $Downloads 'photocraft-windows-x64-portable.zip'
    Get-Download $PhotoCraftUrl $zip 143135209
    # tar.exe (Windows 10 1803+) reads zip files; Expand-Archive fails on this one under PowerShell 5.1
    New-Item -ItemType Directory -Force -Path $PhotoCraft | Out-Null
    & $Tar -xf $zip -C $PhotoCraft
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path (Join-Path $PhotoCraft 'photocraft.exe'))) { throw 'Could not extract PhotoCraft.' }
    Info "installed in $PhotoCraft"
}
New-Item -ItemType Directory -Force -Path $Bridge, (Join-Path $Root 'outputs'), (Join-Path $Root 'logs') | Out-Null

# ---------------------------------------------------------------------------------------------------
Step 'AI models'
if ($SkipModels) {
    Warn 'skipped (-SkipModels)'
} else {
    $list = $Models
    if (-not $SkipViTMatte) { $list += $ViTMatte }
    $total = 0
    foreach ($m in $list) { $total += $m.Size }   # Measure-Object cannot read hashtables in PowerShell 5.1
    $total = $total / 1GB
    Info ("{0} files, {1:N1} GB in total" -f $list.Count, $total)
    foreach ($m in $list) { Get-Download $m.Url (Join-Path $ModelsDir $m.Path) $m.Size $m.Sha }
}

# ---------------------------------------------------------------------------------------------------
Step "The bar's Python environment"
$uv = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uv) {
    Info 'installing uv (Python package manager, astral.sh)...'
    powershell -NoProfile -ExecutionPolicy Bypass -Command 'irm https://astral.sh/uv/install.ps1 | iex' | Out-Null
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    if (-not $uv) { throw 'uv could not be installed; see https://docs.astral.sh/uv/' }
}
$py = Join-Path $Repo '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { & uv venv --python 3.12 (Join-Path $Repo '.venv') | Out-Null }
& uv pip install --python $py -r (Join-Path $Repo 'pyproject.toml')
if ($LASTEXITCODE -ne 0) { throw 'Could not install the Python packages.' }

# ---------------------------------------------------------------------------------------------------
Step 'Configuration and launcher'
$defaultRoot = [IO.Path]::GetFullPath((Split-Path -Parent $Repo))
$config = Join-Path $Repo 'config.toml'
if ($Root -ne $defaultRoot) {
    Set-Content -Encoding UTF8 -Path $config -Value "root = `"$($Root.Replace('\', '/'))`""
    Info "config.toml written (root = $Root)"
} elseif (Test-Path $config) { Info 'config.toml kept' } else { Info 'default layout: no config.toml needed' }

if ($NoShortcut) { Info 'shortcuts skipped (-NoShortcut)' } else {
$shell = New-Object -ComObject WScript.Shell
foreach ($dir in @($Root, [Environment]::GetFolderPath('Desktop'))) {
    $lnk = $shell.CreateShortcut((Join-Path $dir 'PhotoCraft CraftBar.lnk'))
    $lnk.TargetPath = Join-Path $Repo '.venv\Scripts\pythonw.exe'
    $lnk.Arguments = '-m craftbar.launch'
    $lnk.WorkingDirectory = $Repo
    $lnk.IconLocation = (Join-Path $PhotoCraft 'photocraft.exe') + ',0'
    $lnk.Description = 'PhotoCraft with CraftBar (local AI)'
    $lnk.Save()
}
Info "shortcut 'PhotoCraft CraftBar' created in $Root and on the desktop"
}

Write-Host "`nDone. Start 'PhotoCraft CraftBar' (desktop shortcut)." -ForegroundColor Green
Write-Host 'The first generation takes longer: ComfyUI starts and loads the models.'
